"""VehicleService — battery-friendly polling + target-SoC auto-stop.

Polling policy (protects the car's 12 V battery):
* charger idle (DP 101 no_connet, or anything not plugged): **no automatic polling**. One fetch at
  start-up (non-waking endpoint), afterwards only the user's "refresh" button (with cooldown).
* plugged in / charging / waiting (DP 101 connect / charing / wait_charing): fetch immediately on
  plug-in, then every ``BYD_POLL_INTERVAL_SECONDS``. Within 2 % of the target SoC the interval
  shrinks (≥ 60 s) so the auto-stop doesn't overshoot.
* errors back off exponentially (rate limits ≥ 15 min). Nothing here can raise into the charger.

Auto-stop: while the charger is charging and ``soc >= target_soc`` → ``stop_charging()`` (DP 124 =
CloseCharging), sent once per charging episode. If the user restarts charging by hand afterwards,
that is treated as an override until unplug or until the target is changed.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from ..models import ChargerStatus
from ..providers.base import ChargerError, ChargerProvider, DebounceError
from .base import FetchMode, VehicleError, VehicleProvider, VehicleReading

log = logging.getLogger(__name__)

ACTIVE_STATUSES = {ChargerStatus.PLUGGED_IN.value, ChargerStatus.CHARGING.value, ChargerStatus.WAITING.value}
TARGET_CHOICES = (None, 80, 90, 100)
STOP_RESEND_AFTER_S = 120
MAX_BACKOFF_S = 3600


class VehicleService:
    def __init__(
        self,
        provider: VehicleProvider,
        charger: ChargerProvider,
        *,
        poll_interval: float,
        refresh_cooldown: float,
        battery_kwh: float,
        name: str,
        data_file: Path,
        emit: Callable[[dict[str, Any]], None],
        follow_charger: bool = True,
    ):
        self.provider = provider
        self.charger = charger
        self.poll_interval = poll_interval
        self.refresh_cooldown = refresh_cooldown
        self.battery_kwh = battery_kwh
        self.name = name
        self.data_file = data_file
        self._emit = emit
        # False when a *real* car is paired with a *mock* charger: the fake charger's "plugged in /
        # charging" must never make us wake the real car or auto-stop based on it.
        self.follow_charger = follow_charger

        self.reading: VehicleReading | None = None
        self.error: dict[str, Any] | None = None
        self.target_soc: int | None = None
        self.auto_stop: dict[str, Any] | None = None  # last trigger (for UI / log)
        self.mode: FetchMode = "idle"
        self.next_poll_at: float | None = None
        self.refresh_available_at = 0.0
        self.fetching = False

        self._charger_status = ChargerStatus.UNKNOWN.value
        self._errors_in_row = 0
        self._stop_sent_at: float | None = None   # this charging episode
        self._override = False                    # user restarted charging after an auto-stop
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._unsubscribe: Callable[[], None] | None = None

    # ================================================================ lifecycle
    async def start(self) -> None:
        self._load()
        self.provider.on_push(self._on_push)
        self._unsubscribe = self.charger.subscribe(self._on_charger_event)
        self._on_charger_state(self.charger.state.model_dump(mode="json"))
        with contextlib.suppress(Exception):
            await self.provider.start()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        with contextlib.suppress(Exception):
            await self.provider.close()

    # ================================================================ public API
    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        r = self.reading
        eta = None
        if r and r.soc is not None and self._charger_status == "charging":
            target = self.target_soc or 100
            power = self.charger.state.power_kw or 0
            if power > 0.3 and target > r.soc:
                eta = int((target - r.soc) / 100 * self.battery_kwh / (power * 0.92) * 60)
        return {
            "enabled": True,
            "provider": self.provider.name,
            "name": self.name,
            "info": self.provider.info,
            "reading": r.model_dump() if r else None,
            "error": self.error,
            "fetching": self.fetching,
            "polling": {
                "mode": self.mode,
                "interval_s": self._interval() if self.mode == "active" else None,
                "next_poll_at": self.next_poll_at if self.mode == "active" else None,
            },
            "refresh_available_at": self.refresh_available_at,
            "refresh_cooldown_s": self.refresh_cooldown,
            "target_soc": self.target_soc,
            "target_choices": [c for c in TARGET_CHOICES if c is not None],
            "minutes_to_target": eta,
            "auto_stop": self.auto_stop,
            "override": self._override,
            "follow_charger": self.follow_charger,
            "battery_kwh": self.battery_kwh,
            "server_time": now,
        }

    async def refresh(self) -> dict[str, Any]:
        now = time.time()
        if now < self.refresh_available_at:
            wait = round(self.refresh_available_at - now, 1)
            raise DebounceError(f"刷新过于频繁，请 {wait:.0f} 秒后再试（保护车辆小电瓶）", retry_after=wait)
        self.refresh_available_at = now + self.refresh_cooldown
        await self._poll("manual")
        return self.snapshot()

    async def set_target(self, target: int | None) -> dict[str, Any]:
        if target is not None and not 50 <= target <= 100:
            raise ChargerError("目标电量需在 50–100% 之间，或关闭")
        self.target_soc = target
        self._override = False
        self._stop_sent_at = None
        self._save()
        self._log("info", f"目标电量停充：{f'{target}%' if target else '已关闭'}")
        await self._check_auto_stop()
        self._publish()
        return self.snapshot()

    # ================================================================ charger linkage
    def _on_charger_event(self, event: dict[str, Any]) -> None:
        if event.get("type") == "state":
            self._on_charger_state(event["data"])

    def _on_charger_state(self, state: dict[str, Any]) -> None:
        self.provider.on_charger_state(state)
        prev, status = self._charger_status, state.get("status", "unknown")
        self._charger_status = status
        if prev == status:
            return
        if status != "charging":
            self._stop_sent_at = None  # episode over (stopped, unplugged, fault…)
        if status == "charging" and self.auto_stop and prev in ("stopped", "finished", "plugged_in", "waiting"):
            # restarted after an auto-stop within the same plug-in -> respect the user's override
            if self.auto_stop.get("at", 0) > (self._plugged_at or 0):
                self._override = True
                self._log("info", "检测到在自动停充后手动重新启动，本次插枪期间不再自动停充")
        new_mode: FetchMode = "active" if status in ACTIVE_STATUSES and self.follow_charger else "idle"
        if prev not in ACTIVE_STATUSES and status in ACTIVE_STATUSES:
            self._plugged_at = time.time()
        if new_mode != self.mode:
            self.mode = new_mode
            if new_mode == "active":
                self.next_poll_at = time.time()  # fetch right away on plug-in
            else:
                self.next_poll_at = None
                self._override = False
            self._wake.set()
            self._publish()

    _plugged_at: float | None = None

    # ================================================================ polling loop
    def _interval(self) -> float:
        base = self.poll_interval
        r = self.reading
        if self.target_soc and r and r.soc is not None and self._charger_status == "charging" and 0 <= self.target_soc - r.soc <= 2:
            base = min(base, max(60.0, base / 5))  # shrink towards 60 s, never lengthen
        if self._errors_in_row:
            base = min(MAX_BACKOFF_S, base * 2 ** self._errors_in_row)
        return base

    async def _run(self) -> None:
        await self._poll("startup")  # one fetch at start-up (idle -> non-waking endpoint)
        while True:
            timeout = None
            if self.mode == "active" and self.next_poll_at is not None:
                timeout = max(0.0, self.next_poll_at - time.time())
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout)
            if self.mode == "active" and self.next_poll_at is not None and time.time() >= self.next_poll_at:
                await self._poll("auto")

    async def _poll(self, reason: str) -> None:
        mode = self.mode
        self.fetching = True
        self._publish()
        try:
            reading = await self.provider.fetch(mode)
        except VehicleError as e:
            self._errors_in_row += 1
            self.error = {"message": e.message, "kind": e.kind, "at": time.time()}
            log.warning("vehicle fetch failed (%s): %s", reason, e.message)
            self._log("warning", f"车辆数据获取失败：{e.message}")
            if e.retry_after:
                self.refresh_available_at = max(self.refresh_available_at, time.time() + e.retry_after)
        except Exception as e:  # noqa: BLE001 - absolutely never break the loop
            self._errors_in_row += 1
            self.error = {"message": str(e), "kind": "error", "at": time.time()}
            log.exception("vehicle fetch crashed")
        else:
            self._errors_in_row = 0
            self.error = None
            self._accept(reading)
        finally:
            self.fetching = False
            if self.mode == "active":
                self.next_poll_at = time.time() + self._interval()
            self._publish()
        await self._check_auto_stop()

    def _on_push(self, reading: VehicleReading) -> None:
        self._accept(reading)
        self._publish()
        asyncio.get_running_loop().create_task(self._check_auto_stop())

    def _accept(self, reading: VehicleReading) -> None:
        # keep the last known range when the non-waking endpoint doesn't provide one
        if reading.range_km is None and self.reading is not None and self.reading.range_km is not None:
            reading = reading.model_copy(update={"range_km": self.reading.range_km})
        if reading.soc is None and self.reading is not None:
            reading = reading.model_copy(update={"soc": self.reading.soc})
        self.reading = reading
        self._save()

    # ================================================================ auto-stop
    async def _check_auto_stop(self) -> None:
        r, target = self.reading, self.target_soc
        if not self.follow_charger or not target or r is None or r.soc is None or self._override:
            return
        if self._charger_status != "charging" or r.soc < target:
            return
        now = time.time()
        if self._stop_sent_at is not None and now - self._stop_sent_at < STOP_RESEND_AFTER_S:
            return  # already sent for this episode — don't hammer the relay
        reason = f"车辆电量 {r.soc:g}% ≥ 目标 {target}%"
        try:
            await self.charger.stop_charging()
        except DebounceError as e:
            delay = (e.retry_after or 5) + 0.5
            self._log("info", f"自动停充等待继电器保护间隔 {delay:.0f}s 后重试")
            asyncio.get_running_loop().call_later(delay, lambda: asyncio.ensure_future(self._check_auto_stop()))
            return
        except ChargerError as e:
            self._log("warning", f"自动停充失败：{e.message}（下次读取电量时重试）")
            return
        self._stop_sent_at = now
        self.auto_stop = {"at": now, "soc": r.soc, "target": target, "reason": reason}
        self._save()
        self._log("info", f"自动停充：{reason}，已下发 CloseCharging")
        self._publish()

    # ================================================================ persistence / events
    def _load(self) -> None:
        try:
            doc = json.loads(self.data_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as e:  # noqa: BLE001
            log.warning("cannot read %s: %s", self.data_file, e)
            return
        t = doc.get("target_soc")
        self.target_soc = int(t) if t else None
        if doc.get("reading"):
            with contextlib.suppress(Exception):
                self.reading = VehicleReading.model_validate(doc["reading"])
        self.auto_stop = doc.get("auto_stop")

    def _save(self) -> None:
        doc = {
            "target_soc": self.target_soc,
            "reading": self.reading.model_dump() if self.reading else None,
            "auto_stop": self.auto_stop,
        }
        try:
            self.data_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.data_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.data_file)
        except OSError as e:
            log.warning("cannot persist vehicle settings to %s: %s", self.data_file, e)

    def _publish(self) -> None:
        self._emit({"type": "vehicle", "data": self.snapshot()})

    def _log(self, level: str, message: str) -> None:
        getattr(log, level)(message)
        self._emit({"type": "log", "data": {"ts": time.time(), "level": level, "message": f"[车辆] {message}"}})
