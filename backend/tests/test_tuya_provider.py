"""End-to-end test of TuyaLocalChargerProvider against a fake v3.3 device on localhost."""
import asyncio
import time
from pathlib import Path

import pytest

from app.dp_mapping import DpMapping
from app.providers.tuya_local import TuyaLocalChargerProvider
from app.settings import Settings

from .fake_tuya_device import FakeTuyaDevice

KEY = "0123456789abcdef"
MAPPING = DpMapping.load(Path(__file__).resolve().parents[2] / "config" / "dp_mapping.yaml")


async def until(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timeout")


@pytest.fixture()
def device():
    d = FakeTuyaDevice("fakeid000000", KEY, {"101": "connect", "102": 2389, "110": 397, "115": 16, "124": ""})
    yield d
    d.close()


def test_connect_control_and_reconnect(device):
    async def scenario():
        s = Settings(
            mock_mode=False, device_id="fakeid000000", device_ip="127.0.0.1", device_port=device.port,
            local_key=KEY, protocol_version=3.3, control_debounce_seconds=0.5,
            reconnect_min_delay=0.2, reconnect_max_delay=1, socket_timeout=0.2, heartbeat_interval=1,
            poll_interval=2,
        )
        p = TuyaLocalChargerProvider(s, MAPPING)
        events = []
        p.subscribe(events.append)
        await p.start()
        try:
            await until(lambda: p.state.connected)
            assert p.state.voltage_v == 238.9 and p.state.temperature_c == 39.7
            assert p.state.status.value == "plugged_in"

            # pushed updates arrive
            await until(lambda: any(e["type"] == "raw" and "102" in e["data"]["changed"] for e in events))

            await p.set_current(10)
            await p.start_charging()
            await until(lambda: {"124": "OpenCharging"} in device.received)
            assert {"115": 10} in device.received
            await until(lambda: p.state.current_limit_a == 10)

            # network blip -> provider reconnects on its own
            first = device.connections
            device.drop_clients()
            await until(lambda: device.connections > first, timeout=10)
            await until(lambda: p.state.connected)
        finally:
            await p.stop()

    asyncio.run(scenario())
