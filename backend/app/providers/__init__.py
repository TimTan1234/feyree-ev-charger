from __future__ import annotations

from ..dp_mapping import DpMapping
from ..settings import Settings
from .base import ChargerError, ChargerProvider, DebounceError, NotConnectedError, UnsupportedError


def create_provider(settings: Settings, mapping: DpMapping) -> ChargerProvider:
    """Factory: MOCK_MODE=true -> MockChargerProvider, else TuyaLocalChargerProvider."""
    if settings.mock_mode:
        from .mock import MockChargerProvider

        return MockChargerProvider(settings, mapping)
    from .tuya_local import TuyaLocalChargerProvider

    return TuyaLocalChargerProvider(settings, mapping)


__all__ = [
    "ChargerError",
    "ChargerProvider",
    "DebounceError",
    "NotConnectedError",
    "UnsupportedError",
    "create_provider",
]
