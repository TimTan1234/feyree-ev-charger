from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ChargerStatus(str, Enum):
    IDLE = "idle"
    PLUGGED_IN = "plugged_in"
    WAITING = "waiting"  # 已插枪，等待刷卡 / 预约 / 车辆请求
    CHARGING = "charging"
    PAUSED = "paused"
    FINISHED = "finished"
    STOPPED = "stopped"  # 已停用 / 手动停止（DP 101 = stopusing）
    FAULT = "fault"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class ScheduleInfo(BaseModel):
    active: bool = False
    start_at: float | None = None  # unix 秒
    source: Literal["device", "software"] | None = None


class ChargerState(BaseModel):
    status: ChargerStatus = ChargerStatus.UNKNOWN
    device_state_raw: str | None = None
    work_state_raw: str | None = None
    fault_code: int = 0
    faults: list[str] = Field(default_factory=list)    # 置位的 err_* 位名称
    warnings: list[str] = Field(default_factory=list)  # 置位的 warn_* 位名称（不判故障）
    connected: bool = False

    power_kw: float | None = None
    voltage_v: float | None = None
    current_a: float | None = None
    temperature_c: float | None = None
    session_energy_kwh: float | None = None
    last_energy_kwh: float | None = None
    total_energy_kwh: float | None = None
    charge_duration_s: int | None = None
    current_limit_a: int | None = None
    # every other decoded DP (versions, RFID, work_mode, delay/duration DPs, last session log ...)
    device_info: dict[str, Any] = Field(default_factory=dict)

    schedule: ScheduleInfo = Field(default_factory=ScheduleInfo)
    updated_at: float = 0.0


class RawSnapshot(BaseModel):
    dps: dict[str, Any] = Field(default_factory=dict)
    changed: dict[str, Any] = Field(default_factory=dict)
    ts: float = 0.0


class CurrentRequest(BaseModel):
    amps: int = Field(ge=1, le=80)


class ScheduleRequest(BaseModel):
    delay_minutes: int = Field(ge=1, le=24 * 60)


class TargetSocRequest(BaseModel):
    target_soc: int | None = Field(default=None, ge=50, le=100)  # null = off


class ChargeTimerRequest(BaseModel):
    minutes: int | None = Field(default=None, ge=1, le=24 * 60)  # null = off


class DurationLimitRequest(BaseModel):
    hours: int = Field(ge=0, le=24)  # 0 = 不限制
