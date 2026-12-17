"""All runtime configuration comes from environment variables / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from typing_extensions import Annotated

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- mode -------------------------------------------------------------
    mock_mode: bool = True

    # ---- real device (TinyTuya) ------------------------------------------
    device_id: str = ""
    device_ip: str = ""
    local_key: str = ""
    protocol_version: float = 3.4
    device_port: int = 6668

    # ---- DP mapping -------------------------------------------------------
    dp_mapping_path: Path = ROOT_DIR / "config" / "dp_mapping.yaml"

    # ---- control behaviour -----------------------------------------------
    control_debounce_seconds: float = 5.0  # 两次继电器启停之间最小间隔
    # 留空则使用 dp_mapping.yaml 中 current_limit_a.presets
    current_presets: Annotated[list[int], NoDecode] = Field(default_factory=list)
    # software = 后端定时器到点下发启动；device = 写入设备延时 DP（delay_hours，仅整小时）；
    # auto = 整小时且设备支持时用 device，否则 software
    delay_strategy: Literal["software", "device", "auto"] = "software"

    # ---- connection robustness (real device) -----------------------------
    reconnect_min_delay: float = 1.0
    reconnect_max_delay: float = 60.0
    idle_poll_interval: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    heartbeat_interval: float = 10.0
    poll_interval: float = 30.0
    socket_timeout: float = 1.0
    command_timeout: float = 8.0

    # ---- mock ------------------------------------------------------------
    mock_tick_seconds: float = 1.0
    mock_speed: float = 1.0  # >1 加速电量/时长累计，方便看效果
    mock_initial_plugged: bool = True

    # ---- cost (TNB ToU tariff) -------------------------------------------
    tariff_path: Path = ROOT_DIR / "config" / "tariff.yaml"
    mytnb_enabled: bool = False
    mytnb_email: str = ""
    mytnb_password: SecretStr = SecretStr("")
    mytnb_account_number: str = ""
    mytnb_account_is_owner: bool = True
    mytnb_api_token: SecretStr = SecretStr("")
    mytnb_poll_interval_seconds: int = Field(default=900, ge=300)

    # ---- vehicle (BYD via pybyd) -------------------------------------------
    # BYD_ENABLED=false: no vehicle feature at all (card hidden, nothing polled).
    # MOCK_MODE=true -> MockVehicleProvider, otherwise BydVehicleProvider (BYD_USERNAME / BYD_PASSWORD ...).
    byd_enabled: bool = False
    # auto = follow MOCK_MODE; byd = real BYD cloud even while the charger is mocked; mock = always simulated
    vehicle_provider: Literal["auto", "mock", "byd"] = "auto"
    byd_vin: str = ""                          # empty = first vehicle on the account
    byd_poll_interval_seconds: int = 300       # while plugged in / charging
    byd_refresh_cooldown_seconds: int = 60     # manual "refresh" button
    byd_request_timeout: float = 60.0
    # status   = /control/smartCharge/homePage — cloud-cached SoC, does NOT wake the car
    # realtime = vehicleRealTimeRequest — fresh SoC + range, wakes the T-Box
    byd_idle_fetch: Literal["status", "realtime"] = "status"
    byd_active_fetch: Literal["status", "realtime"] = "realtime"
    vehicle_name: str = "BYD M6"
    vehicle_battery_kwh: float = 71.8          # used for ETA estimates and by the mock
    mock_vehicle_initial_soc: float = 42.0
    mock_vehicle_poll_seconds: int = 20        # mock only, so the preview moves

    # ---- persistence -----------------------------------------------------
    data_dir: Path = ROOT_DIR / "data"

    # ---- web -------------------------------------------------------------
    api_token: str = ""  # 非空时 API / WS 需要 Bearer token
    history_minutes: int = 15
    frontend_dist: Path = ROOT_DIR / "frontend" / "dist"
    log_level: str = "INFO"

    @field_validator("current_presets", mode="before")
    @classmethod
    def _split_presets(cls, v):
        if isinstance(v, str):
            return sorted({int(x) for x in v.replace(" ", "").split(",") if x})
        if v is None:
            return []
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
