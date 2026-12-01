from __future__ import annotations

from ..providers.base import ChargerProvider
from ..settings import Settings
from .base import VehicleError, VehicleProvider, VehicleReading
from .service import VehicleService


def _use_mock(settings: Settings) -> bool:
    return settings.vehicle_provider == "mock" or (settings.vehicle_provider == "auto" and settings.mock_mode)


def create_vehicle_provider(settings: Settings) -> VehicleProvider:
    if _use_mock(settings):
        from .mock import MockVehicleProvider

        return MockVehicleProvider(settings.vehicle_battery_kwh, settings.mock_vehicle_initial_soc, settings.vehicle_name)
    from .byd import BydVehicleProvider

    return BydVehicleProvider(settings)


def create_vehicle_service(settings: Settings, charger: ChargerProvider, emit) -> VehicleService | None:
    """None when BYD_ENABLED=false — the charger then runs completely on its own."""
    if not settings.byd_enabled:
        return None
    provider = create_vehicle_provider(settings)
    return VehicleService(
        provider,
        charger,
        poll_interval=settings.mock_vehicle_poll_seconds if _use_mock(settings) else settings.byd_poll_interval_seconds,
        refresh_cooldown=settings.byd_refresh_cooldown_seconds,
        battery_kwh=settings.vehicle_battery_kwh,
        name=settings.vehicle_name,
        data_file=settings.data_dir / "vehicle.json",
        emit=emit,
        # real BYD car + mock charger: don't let the simulated charger drive polling / auto-stop
        follow_charger=not (settings.mock_mode and not _use_mock(settings)),
    )


__all__ = ["VehicleError", "VehicleProvider", "VehicleReading", "VehicleService", "create_vehicle_service"]
