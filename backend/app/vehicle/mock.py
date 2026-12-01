"""MockVehicleProvider — a BYD M6 whose SoC follows the (mock) charger's delivered energy."""
from __future__ import annotations

import time
from typing import Any

from .base import FetchMode, VehicleProvider, VehicleReading

EFFICIENCY = 0.92          # AC wall -> battery
KM_PER_KWH = 6.5           # rough consumption for range estimate


class MockVehicleProvider(VehicleProvider):
    name = "mock"

    def __init__(self, battery_kwh: float, initial_soc: float, model: str):
        super().__init__()
        self.battery_kwh = battery_kwh
        self.soc = float(initial_soc)
        self._last_kwh: float | None = None
        self._charger_status = "unknown"
        self._power_kw = 0.0
        self._data_time = time.time()
        self.info = {"vin": "MOCK0M6000000000", "model": model, "alias": f"{model} (mock)"}

    def on_charger_state(self, state: dict[str, Any]) -> None:
        self._charger_status = state.get("status", "unknown")
        self._power_kw = float(state.get("power_kw") or 0.0)
        e = state.get("session_energy_kwh")
        if e is None:
            return
        if self._last_kwh is not None and e > self._last_kwh:
            self.soc = min(100.0, self.soc + (e - self._last_kwh) * EFFICIENCY / self.battery_kwh * 100)
            self._data_time = time.time()
        self._last_kwh = e

    async def fetch(self, mode: FetchMode) -> VehicleReading:
        status = self._charger_status
        charging = status == "charging" and self.soc < 100
        ttf = None
        if charging and self._power_kw > 0.1:
            ttf = int((100 - self.soc) / 100 * self.battery_kwh / (self._power_kw * EFFICIENCY) * 60)
        return VehicleReading(
            soc=round(self.soc, 1),
            range_km=round(self.soc / 100 * self.battery_kwh * KM_PER_KWH),
            charging="charging" if charging else "waiting" if status == "waiting" else "connected" if status in ("plugged_in", "stopped", "finished") else "not_charging",
            plugged=status not in ("idle", "offline", "unknown"),
            time_to_full_min=ttf,
            charge_power_kw=round(self._power_kw, 2) if charging else None,
            data_time=self._data_time,
            source="mock",
            fetched_at=time.time(),
        )
