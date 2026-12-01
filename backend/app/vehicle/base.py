"""Vehicle telemetry abstraction (read-only)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable, Literal

from pydantic import BaseModel

FetchMode = Literal["idle", "active"]
VehicleCharging = Literal["charging", "waiting", "connected", "not_charging", "unknown"]


class VehicleReading(BaseModel):
    soc: float | None = None              # %
    range_km: float | None = None
    charging: VehicleCharging = "unknown"
    plugged: bool | None = None
    time_to_full_min: int | None = None
    charge_power_kw: float | None = None
    data_time: float | None = None        # when the car reported it (unix s)
    source: str = ""                      # charging_status | realtime | mqtt | mock
    fetched_at: float = 0.0               # when we got it (unix s)


class VehicleError(Exception):
    """Any failure talking to the vehicle cloud. Never propagates into the charger."""

    def __init__(self, message: str, *, kind: str = "error", retry_after: float | None = None):
        super().__init__(message)
        self.message = message
        self.kind = kind  # auth | rate_limit | timeout | unavailable | config | error
        self.retry_after = retry_after


class VehicleProvider(ABC):
    name = "base"

    def __init__(self) -> None:
        self.info: dict[str, Any] = {}
        self._push_cb: Callable[[VehicleReading], None] | None = None

    def on_push(self, cb: Callable[[VehicleReading], None]) -> None:
        """Register a callback for unsolicited updates (e.g. BYD MQTT pushes)."""
        self._push_cb = cb

    async def start(self) -> None:  # pragma: no cover - default no-op
        return None

    async def close(self) -> None:  # pragma: no cover - default no-op
        return None

    @abstractmethod
    async def fetch(self, mode: FetchMode) -> VehicleReading:
        """Read the current state. ``mode`` lets the provider pick a non-waking endpoint when idle."""

    def on_charger_state(self, state: dict[str, Any]) -> None:
        """Charger state updates (used by the mock to simulate SoC)."""
        return None
