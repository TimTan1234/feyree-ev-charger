"""BydVehicleProvider — read-only telemetry through pybyd (https://github.com/jkaberg/pyBYD).

Only *read* endpoints are used — no lock/unlock/climate/charge commands, and no control PIN.

Wake-up hygiene (the 12 V battery):
* ``status``   -> ``get_charging_status()`` = POST /control/smartCharge/homePage. Returns the SoC the
  cloud already has; it does not send a wake-up to the car. Used while idle.
* ``realtime`` -> ``get_vehicle_realtime()`` sends ``vehicleRealTimeRequest`` to the T-Box (wakes it)
  and returns fresh SoC + range. Used only while plugged in / charging, when the car is awake anyway.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from ..settings import ROOT_DIR, Settings
from .base import FetchMode, VehicleError, VehicleProvider, VehicleReading

log = logging.getLogger(__name__)


def load_byd_env(env_file: Path = ROOT_DIR / ".env") -> None:
    """``BydConfig.from_env()`` reads ``os.environ`` only; copy BYD_* from .env (docker env_file already does)."""
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("BYD_") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #")[0].strip().strip("'\"")
        if value:
            os.environ.setdefault(key.strip(), value)


def _ts(dt: Any) -> float | None:
    return dt.timestamp() if hasattr(dt, "timestamp") else None


def _charging_from_state(value: Any) -> str:
    code = getattr(value, "value", value)
    return {1: "charging", 9: "waiting", 15: "connected", 0: "not_charging"}.get(code, "unknown")


def reading_from_realtime(rt: Any, source: str = "realtime") -> VehicleReading:
    state = getattr(rt, "effective_charging_state", None) or rt.charging_state
    full = rt.full_hour * 60 + rt.full_minute if rt.full_hour is not None and rt.full_minute is not None else None
    return VehicleReading(
        soc=rt.elec_percent if rt.elec_percent is not None else rt.power_battery,
        range_km=rt.endurance_mileage if rt.endurance_mileage is not None else rt.ev_endurance,
        charging=_charging_from_state(state),  # type: ignore[arg-type]
        plugged=None,
        time_to_full_min=full,
        charge_power_kw=rt.charge_power,
        data_time=_ts(rt.timestamp),
        source=source,
        fetched_at=time.time(),
    )


def reading_from_status(cs: Any) -> VehicleReading:
    charging = "charging" if cs.is_charging else ("waiting" if cs.wait_status == 1 else "connected") if cs.is_connected else "not_charging"
    if cs.charging_state is None and cs.connect_state is None:
        charging = "unknown"
    return VehicleReading(
        soc=float(cs.soc) if cs.soc is not None else None,
        charging=charging,  # type: ignore[arg-type]
        plugged=cs.is_connected if cs.connect_state is not None else None,
        time_to_full_min=cs.time_to_full_minutes,
        charge_power_kw=cs.charge_power,
        data_time=_ts(cs.update_time),
        source="charging_status",
        fetched_at=time.time(),
    )


class BydVehicleProvider(VehicleProvider):
    name = "byd"

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._client: Any = None
        self._vin: str | None = settings.byd_vin or None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ session
    async def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        from pybyd import BydClient, BydConfig  # imported lazily: only needed when BYD is enabled

        load_byd_env()
        if not os.environ.get("BYD_USERNAME") or not os.environ.get("BYD_PASSWORD"):
            raise VehicleError("未配置 BYD_USERNAME / BYD_PASSWORD", kind="config")
        config = BydConfig.from_env()
        client = BydClient(config, on_vehicle_info=self._on_vehicle_info)
        try:
            await client.async_start()
            await client.login()
            vehicles = await client.get_vehicles()
        except BaseException:
            await client.async_close()
            raise
        if not vehicles:
            await client.async_close()
            raise VehicleError("比亚迪账号下没有绑定车辆", kind="config")
        vehicle = next((v for v in vehicles if v.vin == self._vin), None) if self._vin else vehicles[0]
        if vehicle is None:
            await client.async_close()
            raise VehicleError(f"账号下找不到 BYD_VIN={self._vin}", kind="config")
        self._vin = vehicle.vin
        self.info = {"vin": vehicle.vin, "model": vehicle.model_name, "alias": vehicle.auto_alias or vehicle.model_name}
        self._client = client
        log.info("BYD login ok, vehicle %s…%s (%s)", vehicle.vin[:3], vehicle.vin[-4:], vehicle.model_name)
        return client

    async def _reset(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.async_close()
            except Exception:  # noqa: BLE001
                pass

    async def close(self) -> None:
        await self._reset()

    # ------------------------------------------------------------------ data
    def _on_vehicle_info(self, vin: str, data: Any) -> None:
        """Unsolicited MQTT push from the BYD cloud — free data, no extra request."""
        if vin != self._vin or self._push_cb is None or getattr(data, "elec_percent", None) is None:
            return
        try:
            self._push_cb(reading_from_realtime(data, source="mqtt"))
        except Exception:  # noqa: BLE001
            log.exception("BYD push handling failed")

    async def fetch(self, mode: FetchMode) -> VehicleReading:
        from pybyd import (
            BydAuthenticationError,
            BydDataUnavailableError,
            BydError,
            BydRateLimitError,
            BydServiceBusyError,
            BydTransportError,
        )

        which = self.settings.byd_active_fetch if mode == "active" else self.settings.byd_idle_fetch
        async with self._lock:
            try:
                async with asyncio.timeout(self.settings.byd_request_timeout):
                    client = await self._ensure_client()
                    if which == "realtime":
                        try:
                            return reading_from_realtime(await client.get_vehicle_realtime(self._vin))
                        except BydDataUnavailableError:
                            log.info("BYD realtime unavailable (car asleep?) — falling back to charging status")
                    return reading_from_status(await client.get_charging_status(self._vin))
            except VehicleError:
                raise
            except BydAuthenticationError as e:
                await self._reset()
                raise VehicleError(f"比亚迪登录失效：{e}", kind="auth") from e
            except BydRateLimitError as e:
                raise VehicleError(f"比亚迪云端限流：{e}", kind="rate_limit", retry_after=900) from e
            except (BydServiceBusyError, BydTransportError) as e:
                await self._reset()
                raise VehicleError(f"比亚迪云端暂不可用：{e}", kind="unavailable") from e
            except TimeoutError as e:
                await self._reset()
                raise VehicleError("比亚迪云端请求超时", kind="timeout") from e
            except BydError as e:
                raise VehicleError(f"比亚迪接口错误：{e}") from e
            except Exception as e:  # noqa: BLE001 - aiohttp etc.; must never escape
                await self._reset()
                raise VehicleError(f"车辆数据获取失败：{e}") from e
