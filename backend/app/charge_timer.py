"""Charge timer — "charge for N hours, then stop" (software, independent of the device's DP 119).

* Only time spent in ``charging`` counts (pauses / waiting for a schedule don't).
* Can be armed before starting; counting begins when charging begins.
* When the time is up: ``stop_charging()`` → DP 124 = CloseCharging, sent once (re-sent after
  2 min if the charger is still charging; relay debounce is retried automatically).
* Unplugging cancels an armed timer. State is persisted so a backend restart doesn't lose it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from .providers.base import ChargerError, ChargerProvider, DebounceError

log = logging.getLogger(__name__)

TICK_S = 2.0
MAX_STEP_S = 30.0          # ignore huge gaps (e.g. host suspended) instead of counting them
STOP_RESEND_AFTER_S = 120


class ChargeTimer:
    def __init__(self, charger: ChargerProvider, data_file: Path, emit: Callable[[dict[str, Any]], None], tick: float = TICK_S):
        self.charger = charger
        self.data_file = data_file
        self._emit = emit
        self._tick = tick
        self.target_s: float | None = None
        self.elapsed_s = 0.0
        self.armed_at: float | None = None
        self.result: dict[str, Any] | None = None   # last completed run
        self._last: float | None = None
        self._stop_sent_at: float | None = None
        self._last_published = 0.0
        self._prev_status: str | None = None
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._load()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    # ------------------------------------------------------------------ API
    def set(self, seconds: float | None) -> dict[str, Any]:
        if seconds is not None and not 60 <= seconds <= 24 * 3600:
            raise ChargerError("充电时长需在 1 分钟 – 24 小时之间")
        self.target_s = seconds
        self.elapsed_s = 0.0
        self.armed_at = time.time() if seconds else None
        self._stop_sent_at = None
        self._last = None
        self._save()
        self._log("info", f"定时停充：充满 {_fmt(seconds)} 后自动停止" if seconds else "已取消定时停充")
        self._publish()
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        charging = self.charger.state.status.value == "charging"
        remaining = max(0.0, self.target_s - self.elapsed_s) if self.target_s else None
        return {
            "active": self.target_s is not None,
            "target_s": self.target_s,
            "elapsed_s": round(self.elapsed_s),
            "remaining_s": round(remaining) if remaining is not None else None,
            "counting": bool(self.target_s and charging),
            "ends_at": time.time() + remaining if remaining is not None and charging else None,
            "armed_at": self.armed_at,
            "result": self.result,
        }

    # ------------------------------------------------------------------ loop
    async def _run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001 - never die
                log.exception("charge timer step failed")
            await asyncio.sleep(self._tick)

    async def step(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        status = self.charger.state.status.value
        prev, self._prev_status = self._prev_status, status
        if self.target_s is None:
            self._last = None
            return
        if status == "idle" and prev not in (None, "idle"):  # just unplugged -> cancel the armed timer
            self._log("info", "已拔枪，定时停充取消")
            self.target_s, self.elapsed_s, self.armed_at, self._last = None, 0.0, None, None
            self._save()
            self._publish()
            return
        if status != "charging":  # paused / waiting / not yet plugged: keep the timer, don't count
            self._last = None
            self._stop_sent_at = None
            return
        if self._last is not None:
            self.elapsed_s += min(MAX_STEP_S, max(0.0, now - self._last))
        self._last = now
        if self.elapsed_s >= self.target_s:
            await self._fire()
        elif time.time() - self._last_published > 10:
            self._save()
            self._publish()

    async def _fire(self) -> None:
        if self._stop_sent_at is not None and time.time() - self._stop_sent_at < STOP_RESEND_AFTER_S:
            return
        try:
            await self.charger.stop_charging()
        except DebounceError:
            return  # retried on the next tick
        except ChargerError as e:
            self._log("warning", f"定时停充失败：{e.message}（稍后重试）")
            return
        self._stop_sent_at = time.time()
        self.result = {"at": time.time(), "target_s": self.target_s, "reason": f"已充电 {_fmt(self.target_s)}"}
        self._log("info", f"定时停充：已充电 {_fmt(self.target_s)}，已下发 CloseCharging")
        self.target_s, self.elapsed_s, self.armed_at = None, 0.0, None
        self._save()
        self._publish()

    # ------------------------------------------------------------------ persistence / events
    def _load(self) -> None:
        try:
            doc = json.loads(self.data_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as e:  # noqa: BLE001
            log.warning("cannot read %s: %s", self.data_file, e)
            return
        self.target_s = doc.get("target_s")
        self.elapsed_s = float(doc.get("elapsed_s") or 0)
        self.armed_at = doc.get("armed_at")
        self.result = doc.get("result")

    def _save(self) -> None:
        doc = {"target_s": self.target_s, "elapsed_s": self.elapsed_s, "armed_at": self.armed_at, "result": self.result}
        try:
            self.data_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.data_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.data_file)
        except OSError as e:
            log.warning("cannot persist charge timer: %s", e)

    def _publish(self) -> None:
        self._last_published = time.time()
        self._emit({"type": "timer", "data": self.snapshot()})

    def _log(self, level: str, message: str) -> None:
        getattr(log, level)(message)
        self._emit({"type": "log", "data": {"ts": time.time(), "level": level, "message": message}})


def _fmt(seconds: float | None) -> str:
    if not seconds:
        return "—"
    h, m = int(seconds // 3600), int(seconds % 3600 // 60)
    return f"{h} 小时 {m} 分" if h and m else f"{h} 小时" if h else f"{m} 分钟"
