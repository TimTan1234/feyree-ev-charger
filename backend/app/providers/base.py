"""ChargerProvider abstraction.

Subclasses only implement transport (``_send_dps`` + lifecycle). Everything that is
business logic — start/stop semantics, current limits, relay debounce, delayed
charging, DP decoding and event fan-out — lives here so Mock and real device
behave identically from the API's point of view.
"""
from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

from ..dp_mapping import DpMapping
from ..models import ChargerState, ChargerStatus, RawSnapshot, ScheduleInfo
from ..settings import Settings

log = logging.getLogger(__name__)

Event = dict[str, Any]
DELAY_KEYS = ("delay_hours", "delay_set")
Listener = Callable[[Event], None]


class ChargerError(Exception):
    status_code = 400

    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class DebounceError(ChargerError):
    status_code = 429


class NotConnectedError(ChargerError):
    status_code = 503


class UnsupportedError(ChargerError):
    status_code = 501


class ChargerProvider(ABC):
    name: str = "base"

    def __init__(self, settings: Settings, mapping: DpMapping):
        self.settings = settings
        self.mapping = mapping
        self.state = ChargerState()
        self.raw = RawSnapshot()
        self._listeners: list[Listener] = []
        self._cmd_lock = asyncio.Lock()
        self._last_relay: tuple[str, float] | None = None  # (command, monotonic ts)
        self._schedule = ScheduleInfo()
        self._schedule_task: asyncio.Task | None = None

    # ================================================================ lifecycle
    @abstractmethod
    async def start(self) -> None: ...

    async def stop(self) -> None:
        self._cancel_schedule_task()

    @abstractmethod
    async def _send_dps(self, dps: dict[str, Any]) -> None:
        """Write raw DPs (``{"124": "OpenCharging"}``) to the device."""

    # ================================================================ interface
    async def get_state(self) -> ChargerState:
        return self.state

    def request_refresh(self) -> None:
        """Request an immediate status update. Simulated providers already push live data."""

    def get_raw(self) -> RawSnapshot:
        return self.raw

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Register a push listener; returns an unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    async def start_charging(self) -> str:
        return await self._relay_command("start")

    async def stop_charging(self) -> str:
        if self._schedule.active:
            await self.cancel_delay()
        return await self._relay_command("stop")

    async def set_current(self, amps: int) -> int:
        lo, hi = self.mapping.min_current, self.mapping.max_current
        if not lo <= amps <= hi:
            raise ChargerError(f"电流 {amps}A 超出允许范围 {lo}–{hi}A")
        if self.mapping.get("current_limit_a") is None:
            raise UnsupportedError("current_limit_a 未在 dp_mapping.yaml 中映射")
        async with self._cmd_lock:
            self._require_connected()
            if self.state.current_limit_a == amps:
                return amps
            await self._write({"current_limit_a": amps})
            self._log("info", f"设置充电电流 {amps}A")
        return amps

    def _delay_field(self):
        f = self.mapping.first_mapped(*DELAY_KEYS)
        return f if f is not None and f.writable else None

    def _use_device_delay(self, minutes: int) -> bool:
        strategy = self.settings.delay_strategy
        f = self._delay_field()
        if strategy == "software" or f is None:
            if strategy == "device" and f is None:
                raise UnsupportedError("DELAY_STRATEGY=device 但 dp_mapping.yaml 中没有 delay_hours / delay_set")
            return False
        whole_hours = minutes % 60 == 0
        in_range = f.max is None or (minutes / 60 if f.unit == "h" else minutes) <= f.max
        if f.unit == "h" and not whole_hours:
            if strategy == "device":
                raise ChargerError("设备延时 DP 以小时为单位，请选择整小时")
            return False
        if not in_range:
            if strategy == "device":
                raise ChargerError(f"超出设备延时上限 {f.max:g}{f.unit or ''}")
            return False
        return True

    async def set_delay(self, minutes: int) -> ScheduleInfo:
        """Delay start by ``minutes`` — device DP (delay_hours) or a software timer, see DELAY_STRATEGY."""
        self._require_connected()
        start_at = time.time() + minutes * 60
        if self._use_device_delay(minutes):
            f = self._delay_field()
            assert f is not None
            async with self._cmd_lock:
                await self._write({f.key: minutes / 60 if f.unit == "h" else minutes})
            self._cancel_schedule_task()
            self._schedule = ScheduleInfo(active=True, start_at=start_at, source="device")
        else:
            self._cancel_schedule_task()
            self._schedule = ScheduleInfo(active=True, start_at=start_at, source="software")
            self._schedule_task = asyncio.create_task(self._run_software_schedule(start_at))
        self._log("info", f"已预约 {minutes} 分钟后开始充电（{self._schedule.source}）")
        self._publish_state()
        return self._schedule

    async def cancel_delay(self) -> None:
        if self._schedule.source == "device" and (f := self._delay_field()) is not None:
            async with self._cmd_lock:
                await self._write({f.key: 0})
        self._cancel_schedule_task()
        if self._schedule.active:
            self._log("info", "已取消预约充电")
        self._schedule = ScheduleInfo()
        self._publish_state()

    async def set_duration_limit(self, hours: int) -> int:
        """定时充电时长（充满 N 小时自动停止，0 = 不限制）— written to duration_limit_hours DP."""
        f = self.mapping.get("duration_limit_hours")
        if f is None or not f.writable:
            raise UnsupportedError("duration_limit_hours 未在 dp_mapping.yaml 中映射")
        if f.max is not None and hours > f.max:
            raise ChargerError(f"超出设备上限 {f.max:g} 小时")
        async with self._cmd_lock:
            self._require_connected()
            await self._write({f.key: hours})
        self._log("info", f"设置充电时长限制 {hours} 小时" if hours else "取消充电时长限制")
        return hours

    def reload_mapping(self, mapping: DpMapping) -> None:
        self.mapping = mapping
        self._rebuild_state()
        self._emit({"type": "mapping", "data": mapping.describe()})
        self._log("info", f"已重新加载 DP 映射（{len(mapping.fields)} 项）")

    # ================================================================ internals
    async def _relay_command(self, cmd: str) -> str:
        async with self._cmd_lock:
            self._require_connected()
            now = time.monotonic()
            window = self.settings.control_debounce_seconds
            if self._last_relay is not None:
                last_cmd, last_ts = self._last_relay
                elapsed = now - last_ts
                if elapsed < window:
                    if last_cmd == cmd:
                        return "ignored_duplicate"  # 连点：幂等忽略
                    raise DebounceError(
                        f"为保护继电器，{window:.0f} 秒内不能反复启停，请 {window - elapsed:.1f} 秒后再试",
                        retry_after=round(window - elapsed, 1),
                    )
            await self._write(self._relay_payload(cmd))
            self._last_relay = (cmd, time.monotonic())
            self._log("info", "下发启动充电指令" if cmd == "start" else "下发停止充电指令")
            return "sent"

    def _relay_payload(self, cmd: str) -> dict[str, Any]:
        # Feyree: start/stop ONLY via ChargingOperation (DP 124). DP 18 `switch` is ineffective
        # on this firmware, so there is deliberately no fallback write.
        op = self.mapping.get("charging_operation")
        if op is None or not op.writable or not op.commands.get(cmd):
            raise UnsupportedError(f"dp_mapping.yaml 中缺少 charging_operation.commands.{cmd}")
        return {"charging_operation": op.commands[cmd]}

    async def _write(self, logical: dict[str, Any]) -> None:
        raw: dict[str, Any] = {}
        for key, value in logical.items():
            dp_id, encoded = self.mapping.encode(key, value)
            raw[dp_id] = encoded
        self._log("tx", f"TX {raw}")
        await self._send_dps(raw)

    def _require_connected(self) -> None:
        if not self.state.connected:
            raise NotConnectedError("设备未连接")

    async def _run_software_schedule(self, start_at: float) -> None:
        try:
            await asyncio.sleep(max(0.0, start_at - time.time()))
            self._schedule = ScheduleInfo()
            for attempt in range(5):
                try:
                    await self.start_charging()
                    self._log("info", "预约时间到，已自动启动充电")
                    break
                except DebounceError as e:
                    await asyncio.sleep(e.retry_after or 1)
                except ChargerError as e:
                    self._log("warning", f"预约启动失败（第 {attempt + 1} 次）：{e.message}")
                    await asyncio.sleep(10)
        except asyncio.CancelledError:
            pass
        finally:
            if self._schedule_task is asyncio.current_task():
                self._schedule_task = None
            self._publish_state()

    def _cancel_schedule_task(self) -> None:
        if self._schedule_task is not None and self._schedule_task is not asyncio.current_task():
            self._schedule_task.cancel()
        self._schedule_task = None

    # ---- state / events ------------------------------------------------------
    def _apply_dps(self, update: dict[str, Any], *, replace: bool = False) -> None:
        """Merge a (partial) raw dps update from the device and push events."""
        update = {str(k): v for k, v in update.items()}
        old = self.raw.dps
        changed = {k: v for k, v in update.items() if old.get(k) != v}
        if replace:
            changed.update({k: None for k in old.keys() - update.keys()})
            merged = dict(update)
        else:
            merged = {**old, **update}
        self.raw = RawSnapshot(dps=merged, changed=changed, ts=time.time())
        if changed:
            self._emit({"type": "raw", "data": self.raw.model_dump()})
        self._rebuild_state()

    def _set_connected(self, connected: bool) -> None:
        if self.state.connected != connected:
            self.state.connected = connected
            self._log("info" if connected else "warning", "设备已连接" if connected else "设备连接断开")
            self._rebuild_state()

    def _rebuild_state(self) -> None:
        state = self.mapping.build_state(self.raw.dps, self.state)
        if not state.connected:
            state.status = ChargerStatus.OFFLINE
        if self._schedule.source == "device":
            f = self._delay_field()
            prev = self.state.device_info.get(f.key) if f is not None else None
            now_val = state.device_info.get(f.key) if f is not None else None
            # device counted down to / was reset to 0, or charging began -> schedule done
            if state.status == ChargerStatus.CHARGING or (prev not in (None, 0) and now_val == 0):
                self._schedule = ScheduleInfo()
        self.state = state
        self._publish_state()

    def _publish_state(self) -> None:
        self.state.schedule = self._schedule.model_copy()
        self.state.updated_at = time.time()
        self._emit({"type": "state", "data": self.state.model_dump(mode="json")})

    def _log(self, level: str, message: str) -> None:
        getattr(log, {"tx": "info", "rx": "debug"}.get(level, level))("[%s] %s", self.name, message)
        if level != "debug":
            self._emit({"type": "log", "data": {"ts": time.time(), "level": level, "message": message}})

    def _emit(self, event: Event) -> None:
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # pragma: no cover - a broken listener must not kill the provider
                log.exception("listener failed")
