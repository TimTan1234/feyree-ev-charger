"""MockChargerProvider — a physics-ish simulation of a single-phase AC charger.

It speaks *raw DPs* in both directions, exactly like the real device:

* commands arrive through ``_send_dps`` as e.g. ``{"124": "OpenCharging"}`` and are
  interpreted via ``dp_mapping.yaml``;
* every tick the simulation is encoded back into a raw ``dps`` dict (with the
  configured scale factors) and pushed through the same decoder as the real device.

So the DP Debug Panel shows realistic data, and mistakes in scale/mapping show up
in mock mode too.
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Any

from ..dp_mapping import DpMapping, format_duration
from ..models import ChargerStatus
from ..settings import Settings
from .base import ChargerError, ChargerProvider

NOMINAL_VOLTAGE = 238.0
AMBIENT_C = 29.0
CAR_MAX_A = 32.0  # on-board charger limit of the simulated car

MOCK_ACTIONS = ("plug", "unplug", "fault", "clear_fault")

# Initial values for DPs the simulation doesn't model physically (logical key -> value).
# Writable ones are echoed back when written, like a real device would.
MOCK_DEVICE_INFO: dict[str, Any] = {
    "online_state": "online",
    "switch": False,  # DP 18: ineffective on Feyree, just reported
    "work_mode": "charge_now",
    "rfid_enabled": False,
    "delay_hours": 0,
    "delay_set": 0,
    "duration_limit_hours": 0,
    "phase_flag": "Single_phase",
    "max_set_a": "Max32A",
    "system_version": "HW V1.0,SW V1.0.3 (mock)",
    "hw_version": "HV 1.0.01",
    "sw_version": "SV 1.0.01",
    "service_contact": "mock",
    "balance_energy": 32,
    "last_session_log.start_time": "26-11-06 20:08:43",
    "last_session_log.mode": "ID:PLUG",
    "last_session_log.duration": "02:21:02",
    "last_session_log.energy": "12.3kWh",
    "last_session_log.seq": "U11M06L",
}


class MockChargerProvider(ChargerProvider):
    name = "mock"

    def __init__(self, settings: Settings, mapping: DpMapping):
        super().__init__(settings, mapping)
        self.status = ChargerStatus.PLUGGED_IN if settings.mock_initial_plugged else ChargerStatus.IDLE
        self.limit_a = 16
        self.current = 0.0
        self.voltage = NOMINAL_VOLTAGE
        self.temp = AMBIENT_C + 2
        self.session_kwh = 0.0
        self.last_kwh = 12.34
        self.total_kwh = 1234.5
        self.duration_s = 0.0
        self.fault_bits = 0
        self.last_op: str | None = "WaitOperation"
        self.info: dict[str, Any] = dict(MOCK_DEVICE_INFO)
        self.session_started: float | None = None
        self.delay_until: float | None = None  # sim-time when device-side delay expires
        self.sim_clock = 0.0
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._log("info", f"Mock 模式启动（tick={self.settings.mock_tick_seconds}s, speed×{self.settings.mock_speed}）")
        await asyncio.sleep(0.3)  # pretend to connect
        self._set_connected(True)
        self._publish_sim()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        await super().stop()
        if self._task:
            self._task.cancel()

    def reload_mapping(self, mapping: DpMapping) -> None:
        self.raw.dps = {}  # DP ids may have changed — drop stale keys
        super().reload_mapping(mapping)
        self._publish_sim()

    # ------------------------------------------------------------------ commands
    async def _send_dps(self, dps: dict[str, Any]) -> None:
        await asyncio.sleep(random.uniform(0.05, 0.25))  # LAN latency
        m = self.mapping
        op, cur = m.get("charging_operation"), m.get("current_limit_a")
        for dp_id, value in dps.items():
            if op and dp_id == op.dp_id:
                self.last_op = value
                if value == op.commands.get("start"):
                    self._sim_start()
                elif value == op.commands.get("stop"):
                    self._sim_stop()
                else:
                    self._log("warning", f"Mock 设备：未知的 {op.code} 指令 {value!r}，已忽略")
            elif cur and dp_id == cur.dp_id:
                self.limit_a = int(cur.decode(value))
            elif (f := m.by_dp.get(dp_id)) is not None and f.writable:
                self.info[f.key] = f.decode(value)  # echo back
                if f.key in ("delay_hours", "delay_set"):
                    secs = float(f.decode(value)) * (3600 if f.unit == "h" else 60)
                    self.delay_until = self.sim_clock + secs if secs > 0 else None
                    if secs > 0 and self.status == ChargerStatus.PLUGGED_IN:
                        self.status = ChargerStatus.WAITING
                    elif secs <= 0 and self.status == ChargerStatus.WAITING:
                        self.status = ChargerStatus.PLUGGED_IN
            else:
                self._log("warning", f"Mock 设备：写入未建模/只读 DP {dp_id}={value!r}，已忽略")
        self._publish_sim()

    async def mock_action(self, action: str) -> None:
        if action == "plug":
            if self.status == ChargerStatus.IDLE:
                self.status = ChargerStatus.PLUGGED_IN
        elif action == "unplug":
            self.status = ChargerStatus.IDLE
            self.current = 0.0
            if self.session_kwh > 0:
                self.last_kwh = self.session_kwh
            self.session_kwh = 0.0
            self.duration_s = 0.0
            self.session_started = None
        elif action == "fault":
            self.fault_bits = 0b100  # e.g. over-temperature bit
            self.status = ChargerStatus.FAULT
        elif action == "clear_fault":
            self.fault_bits = 0
            if self.status == ChargerStatus.FAULT:
                self.status = ChargerStatus.PLUGGED_IN
        else:
            raise ChargerError(f"未知 mock 动作: {action}")
        self._log("info", f"[Mock] 模拟动作：{action}")
        self._publish_sim()

    def _sim_start(self) -> None:
        if self.status == ChargerStatus.CHARGING:
            return
        if self.status in (ChargerStatus.IDLE, ChargerStatus.FAULT):
            self._log("warning", "Mock 设备：未插枪或故障中，桩忽略了启动指令")
            return
        # DP 112 is cleared only on unplug, so a stop/start without unplugging keeps accumulating
        if self.session_started is None:
            self.session_started = time.time()
        self.status = ChargerStatus.CHARGING
        self.delay_until = None
        for key in ("delay_hours", "delay_set"):
            self.info[key] = 0

    def _sim_stop(self, manual: bool = True) -> None:
        if self.status in (ChargerStatus.CHARGING, ChargerStatus.PAUSED):
            # manual CloseCharging -> stopusing; automatic end (duration limit) -> finish
            self.status = ChargerStatus.STOPPED if manual else ChargerStatus.FINISHED
            self.last_kwh = self.session_kwh
            started = time.localtime(self.session_started or time.time())
            self.info["last_session_log.start_time"] = time.strftime("%y-%m-%d %H:%M:%S", started)
            self.info["last_session_log.duration"] = format_duration(self.duration_s)
            self.info["last_session_log.energy"] = f"{self.session_kwh:.1f}kWh"
            self.info["last_session_log.mode"] = "ID:APP"

    # ------------------------------------------------------------------ simulation
    async def _loop(self) -> None:
        tick = self.settings.mock_tick_seconds
        last = time.monotonic()
        while True:
            await asyncio.sleep(tick)
            now = time.monotonic()
            self._step((now - last) * self.settings.mock_speed)
            last = now
            self._publish_sim()

    def _step(self, dt: float) -> None:
        self.sim_clock += dt
        if self.delay_until is not None and self.sim_clock >= self.delay_until:
            self._log("info", "[Mock] 设备端延时到期，自动开始充电")
            self._sim_start()
        limit_h = float(self.info.get("duration_limit_hours") or 0)
        if self.status == ChargerStatus.CHARGING and limit_h and self.duration_s >= limit_h * 3600:
            self._log("info", f"[Mock] 达到充电时长上限 {limit_h:g}h，自动停止")
            self._sim_stop(manual=False)
        charging = self.status == ChargerStatus.CHARGING
        target = min(self.limit_a, CAR_MAX_A) * random.uniform(0.975, 0.995) if charging else 0.0
        # first-order ramp (car OBC soft-start ≈ 3 s)
        self.current += (target - self.current) * min(1.0, dt / 3.0)
        if not charging and self.current < 0.05:
            self.current = 0.0
        self.voltage = NOMINAL_VOLTAGE - 0.08 * self.current + random.gauss(0, 0.6)
        power_kw = self.voltage * self.current * 0.995 / 1000
        if charging:
            self.session_kwh += power_kw * dt / 3600
            self.total_kwh += power_kw * dt / 3600
            self.duration_s += dt
        # temperature: approaches ambient + k·I with τ = 600 s
        temp_target = AMBIENT_C + 0.45 * self.current
        self.temp += (temp_target - self.temp) * min(1.0, dt / 600) + random.gauss(0, 0.03)

    def _publish_sim(self) -> None:
        m = self.mapping
        power_kw = self.voltage * self.current * 0.995 / 1000
        values: dict[str, Any] = {
            "voltage_a": self.voltage,
            "current_a": self.current,
            "power_kw": power_kw,
            "temperature": self.temp,
            "energy_session_kwh": self.session_kwh,
            "energy_once_kwh": self.last_kwh,
            "total_energy_kwh": self.total_kwh,
            "current_limit_a": self.limit_a,
            "fault": self.fault_bits,
        }
        raw: dict[str, Any] = {}
        for key, val in values.items():
            f = m.get(key)
            if f is not None:
                raw[f.dp_id] = f.encode(val)  # type: ignore[index]
        status_key = self.status.value
        for key in ("device_state", "work_state"):
            f = m.get(key)
            enum = m.reverse_enum(key, status_key)
            if f is not None and enum is not None:
                raw[f.dp_id] = enum  # type: ignore[index]
        if (f := m.get("charging_duration")) is not None:
            raw[f.dp_id] = format_duration(self.duration_s)  # type: ignore[index]
        for key, val in self.info.items():
            f = m.get(key)
            if f is not None and f.dp_id not in raw:
                raw[f.dp_id] = val if f.type in ("string", "enum") else f.encode(val)  # type: ignore[index]
        if (f := m.get("charging_operation")) is not None and self.last_op is not None:
            raw[f.dp_id] = self.last_op  # type: ignore[index]
        self._apply_dps(raw)
