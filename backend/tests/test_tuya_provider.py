"""End-to-end test of TuyaLocalChargerProvider against a fake v3.3 device on localhost."""
import asyncio
import time
from pathlib import Path

import pytest

from app.dp_mapping import DpMapping
from app.models import ChargerStatus
from app.providers.base import NotConnectedError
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


@pytest.fixture()
def idle_device():
    d = FakeTuyaDevice("fakeid000000", KEY, {"101": "no_connet", "115": 16}, push_interval=None)
    yield d
    d.close()


def provider_for(device, **options):
    return TuyaLocalChargerProvider(Settings(
        mock_mode=False, device_id=device.dev_id, device_ip="127.0.0.1", device_port=device.port,
        local_key=KEY, protocol_version=3.3, socket_timeout=0.1, **options,
    ), MAPPING)


def test_charger_poll_intervals(monkeypatch):
    for name in ("IDLE_POLL_INTERVAL", "POLL_INTERVAL", "HEARTBEAT_INTERVAL"):
        monkeypatch.delenv(name, raising=False)
    s = Settings()
    assert (s.idle_poll_interval, s.poll_interval, s.heartbeat_interval) == (120, 30, 10)
    monkeypatch.setenv("IDLE_POLL_INTERVAL", "300")
    monkeypatch.setenv("POLL_INTERVAL", "15")
    s = Settings()
    assert (s.idle_poll_interval, s.poll_interval) == (300, 15)


def test_idle_closes_between_polls_and_switches_to_live_until_unplug(idle_device):
    async def scenario():
        d = idle_device
        p = provider_for(d, idle_poll_interval=0.6, heartbeat_interval=0.12, poll_interval=0.35)
        events = []
        p.subscribe(events.append)
        await p.start()
        try:
            await until(lambda: p.state.status == ChargerStatus.IDLE and not d.connected)
            events.clear()
            await asyncio.sleep(0.4)  # longer than the active heartbeat and poll intervals
            assert d.commands == [10] and p.state.connected
            await until(lambda: d.connections == 2 and not d.connected, timeout=2)
            assert d.commands == [10, 10]
            d.dps["101"] = "connect"  # no push possible until the next short poll
            await until(lambda: p.state.status == ChargerStatus.PLUGGED_IN, timeout=2)
            await until(lambda: d.commands.count(10) >= 4 and 9 in d.commands, timeout=2)
            assert d.connected and d.connections == 3
            d.push({"101": "charing"})
            await until(lambda: p.state.status == ChargerStatus.CHARGING)
            d.push({"102": 2355})  # partial update keeps the active session
            await until(lambda: p.state.voltage_v == 235.5)
            assert d.connected and d.connections == 3
            d.push({"101": "no_connet"})
            await until(lambda: p.state.status == ChargerStatus.IDLE and not d.connected)
            assert p.state.connected
            assert all(e["data"]["connected"] for e in events if e["type"] == "state")
            assert not any(e["data"]["level"] == "warning" for e in events if e["type"] == "log")
        finally:
            await p.stop()

    asyncio.run(scenario())


def test_mapped_idle_and_fault_priority(idle_device):
    async def scenario():
        d = idle_device
        d.dps = {"3": "charger_free", "10": 1}  # a fault takes priority over idle
        p = provider_for(d)
        await p.start()
        try:
            await until(lambda: p.state.status == ChargerStatus.FAULT)
            assert d.connected
            d.push({"10": 0})
            await until(lambda: p.state.status == ChargerStatus.IDLE and not d.connected)
            assert p.state.connected and d.commands == [10]
        finally:
            await p.stop()

    asyncio.run(scenario())


def test_idle_refresh_and_controls_wake_without_waiting_for_poll(idle_device):
    async def scenario():
        d = idle_device
        p = provider_for(d, idle_poll_interval=300)
        await p.start()
        try:
            await until(lambda: p.state.connected and not d.connected)
            d.dps["102"] = 2370
            p.request_refresh()
            await until(lambda: p.state.voltage_v == 237 and not d.connected, timeout=2)
            assert d.commands == [10, 10]

            await asyncio.wait_for(p.set_current(10), timeout=2)
            await until(lambda: p.state.current_limit_a == 10 and not d.connected)
            assert d.commands == [10, 10, 10, 7]
            d.dps["101"] = "wait_charing"
            assert await asyncio.wait_for(p.start_charging(), timeout=2) == "sent"
            await until(lambda: p.state.status == ChargerStatus.WAITING and len(d.received) == 2)
            assert d.connected and d.connections == 4
            assert d.commands == [10, 10, 10, 7, 10, 7]
            assert d.received == [{"115": 10}, {"124": "OpenCharging"}]
            assert await p.start_charging() == "ignored_duplicate"
        finally:
            await asyncio.wait_for(p.stop(), timeout=2)

    asyncio.run(scenario())


def test_idle_failed_wake_rejects_command_and_recovers(idle_device, monkeypatch):
    async def scenario():
        d = idle_device
        p = provider_for(d, idle_poll_interval=300, reconnect_min_delay=0.3)
        await p.start()
        try:
            await until(lambda: p.state.connected and not d.connected)
            # The first wake cannot read the device. Never replay that write on reconnect.
            with monkeypatch.context() as patch:
                patch.setattr(d, "_handle", lambda cmd, payload: None)
                with pytest.raises(NotConnectedError):
                    await asyncio.wait_for(p.start_charging(), timeout=2)
                await until(lambda: not p.state.connected, timeout=1)
            await until(lambda: p.state.connected and not d.connected, timeout=2)
            assert d.received == []
            assert d.commands == [10, 10]
        finally:
            await asyncio.wait_for(p.stop(), timeout=2)

    asyncio.run(scenario())


def test_live_socket_refreshes_for_relay_but_not_current_setting(idle_device):
    async def scenario():
        d = idle_device
        d.dps["101"] = "charing"
        p = provider_for(d)
        await p.start()
        try:
            await until(lambda: p.state.status == ChargerStatus.CHARGING)
            await p.set_current(10)
            await until(lambda: p.state.current_limit_a == 10)
            assert d.commands == [10, 7]
            assert await p.stop_charging() == "sent"
            await until(lambda: {"124": "CloseCharging"} in d.received)
            assert d.commands == [10, 7, 10, 7]
            assert d.connections == 1
            d.dps["101"] = "no_connet"
            p.request_refresh()
            await until(lambda: p.state.status == ChargerStatus.IDLE and not d.connected, timeout=2)
            assert d.commands == [10, 7, 10, 7, 10]
        finally:
            await p.stop()

    asyncio.run(scenario())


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
