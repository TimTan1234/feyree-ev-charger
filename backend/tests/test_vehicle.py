import asyncio
import json
import time

import pytest

from app.models import ChargerState, ChargerStatus
from app.providers.base import DebounceError
from app.vehicle.base import VehicleError, VehicleProvider, VehicleReading
from app.vehicle.service import VehicleService


# ----------------------------------------------------------------------------- fakes
class FakeCharger:
    def __init__(self, status="idle"):
        self.state = ChargerState(connected=True, status=ChargerStatus(status), power_kw=7.0)
        self.listeners = []
        self.stops = 0
        self.debounce_once = False

    def subscribe(self, fn):
        self.listeners.append(fn)
        return lambda: self.listeners.remove(fn)

    def set_status(self, status):
        self.state.status = ChargerStatus(status)
        for fn in list(self.listeners):
            fn({"type": "state", "data": self.state.model_dump(mode="json")})

    async def stop_charging(self):
        if self.debounce_once:
            self.debounce_once = False
            raise DebounceError("wait", retry_after=0.1)
        self.stops += 1
        self.set_status("stopped")
        return "sent"


class FakeProvider(VehicleProvider):
    name = "fake"

    def __init__(self, soc=50.0, fail: Exception | None = None):
        super().__init__()
        self.soc, self.fail, self.calls = soc, fail, []

    async def fetch(self, mode):
        self.calls.append(mode)
        if self.fail:
            raise self.fail
        return VehicleReading(soc=self.soc, source="fake", fetched_at=time.time())


def make(provider, charger, tmp_path, interval=0.1, cooldown=0.2):
    events = []
    svc = VehicleService(provider, charger, poll_interval=interval, refresh_cooldown=cooldown, battery_kwh=71.8,
                         name="BYD M6", data_file=tmp_path / "vehicle.json", emit=events.append)
    return svc, events


# ----------------------------------------------------------------------------- polling policy
def test_idle_does_not_poll_and_plugin_does(tmp_path):
    async def scenario():
        charger, prov = FakeCharger("idle"), FakeProvider()
        svc, _ = make(prov, charger, tmp_path)
        await svc.start()
        await asyncio.sleep(0.5)
        assert prov.calls == ["idle"]           # only the start-up fetch
        charger.set_status("plugged_in")        # DP 101 connect
        await asyncio.sleep(0.45)
        assert prov.calls.count("active") >= 3  # immediate + every 0.1 s
        charger.set_status("idle")              # unplug
        n = len(prov.calls)
        await asyncio.sleep(0.4)
        assert len(prov.calls) == n
        await svc.stop()
    asyncio.run(scenario())


def test_refresh_cooldown(tmp_path):
    async def scenario():
        svc, _ = make(FakeProvider(), FakeCharger("idle"), tmp_path, cooldown=60)
        await svc.start()
        await svc.refresh()
        with pytest.raises(DebounceError) as e:
            await svc.refresh()
        assert 0 < e.value.retry_after <= 60
        await svc.stop()
    asyncio.run(scenario())


def test_errors_are_isolated_and_back_off(tmp_path):
    async def scenario():
        charger = FakeCharger("charging")
        prov = FakeProvider(fail=RuntimeError("boom"))
        svc, _ = make(prov, charger, tmp_path, interval=0.05)
        await svc.start()
        await asyncio.sleep(0.6)
        assert svc.error and svc.error["message"] == "boom"
        assert len(prov.calls) < 8              # exponential backoff, not 12 calls
        prov.fail = VehicleError("限流", kind="rate_limit", retry_after=900)
        svc.refresh_available_at = 0
        await svc.refresh()
        assert svc.error["kind"] == "rate_limit" and svc.refresh_available_at > time.time() + 800
        assert charger.stops == 0
        await svc.stop()
    asyncio.run(scenario())


# ----------------------------------------------------------------------------- auto-stop
def test_auto_stop_once_and_manual_override(tmp_path):
    async def scenario():
        charger, prov = FakeCharger("charging"), FakeProvider(soc=79)
        svc, events = make(prov, charger, tmp_path, interval=0.05)
        await svc.start()
        await svc.set_target(80)
        await asyncio.sleep(0.15)
        assert charger.stops == 0
        prov.soc = 80.5
        await asyncio.sleep(0.2)
        assert charger.stops == 1 and charger.state.status == ChargerStatus.STOPPED
        assert svc.auto_stop["target"] == 80 and "80.5" in svc.auto_stop["reason"]
        assert any(e["type"] == "log" and "自动停充" in e["data"]["message"] for e in events)
        # user restarts charging by hand -> override, no second stop
        charger.set_status("charging")
        await asyncio.sleep(0.3)
        assert charger.stops == 1 and svc.snapshot()["override"] is True
        # changing the target clears the override and applies again
        await svc.set_target(80)
        assert charger.stops == 2
        await svc.stop()
    asyncio.run(scenario())


def test_auto_stop_retries_after_relay_debounce(tmp_path):
    async def scenario():
        charger, prov = FakeCharger("charging"), FakeProvider(soc=95)
        charger.debounce_once = True
        svc, _ = make(prov, charger, tmp_path, interval=10)
        await svc.start()
        await svc.set_target(90)
        await asyncio.sleep(0.9)
        assert charger.stops == 1
        await svc.stop()
    asyncio.run(scenario())


def test_target_persisted(tmp_path):
    async def scenario():
        svc, _ = make(FakeProvider(soc=61), FakeCharger("idle"), tmp_path)
        await svc.start()
        await asyncio.sleep(0.05)  # let the start-up fetch run
        await svc.set_target(90)
        await svc.stop()
        doc = json.loads((tmp_path / "vehicle.json").read_text())
        assert doc["target_soc"] == 90 and doc["reading"]["soc"] == 61
        svc2, _ = make(FakeProvider(fail=VehicleError("offline")), FakeCharger("idle"), tmp_path)
        await svc2.start()
        await asyncio.sleep(0.05)
        assert svc2.target_soc == 90 and svc2.reading.soc == 61  # last known value survives a restart
        await svc2.stop()
    asyncio.run(scenario())


# ----------------------------------------------------------------------------- BYD provider (no network)
def test_byd_conversions():
    from pybyd import ChargingStatus, VehicleRealtimeData

    from app.vehicle.byd import reading_from_realtime, reading_from_status

    rt = VehicleRealtimeData.model_validate({"elecPercent": 55, "enduranceMileage": 300, "chargeState": 1, "fullHour": 1, "fullMinute": 30, "time": 1796112000})
    r = reading_from_realtime(rt)
    assert (r.soc, r.range_km, r.charging, r.time_to_full_min) == (55, 300, "charging", 90)
    cs = ChargingStatus.model_validate({"elecPercent": 61, "chargingState": 0, "connectState": 1, "updateTime": 1796112000})
    s = reading_from_status(cs)
    assert (s.soc, s.charging, s.plugged, s.range_km) == (61, "connected", True, None)
    assert s.data_time == 1796112000


def test_byd_errors_are_wrapped(monkeypatch):
    from pybyd import BydRateLimitError

    from app.settings import Settings
    from app.vehicle.byd import BydVehicleProvider

    class Client:
        async def get_charging_status(self, vin):
            raise BydRateLimitError("too many")

    p = BydVehicleProvider(Settings(byd_enabled=True))

    async def fake_ensure():
        return Client()

    monkeypatch.setattr(p, "_ensure_client", fake_ensure)
    with pytest.raises(VehicleError) as e:
        asyncio.run(p.fetch("idle"))
    assert e.value.kind == "rate_limit"


def test_byd_missing_credentials(monkeypatch):
    from app.settings import Settings
    from app.vehicle import byd

    monkeypatch.delenv("BYD_USERNAME", raising=False)
    monkeypatch.setattr(byd, "load_byd_env", lambda *a, **k: None)
    with pytest.raises(VehicleError) as e:
        asyncio.run(byd.BydVehicleProvider(Settings(byd_enabled=True)).fetch("idle"))
    assert e.value.kind == "config"


def test_near_target_interval_only_shrinks(tmp_path):
    charger = FakeCharger("charging")
    svc, _ = make(FakeProvider(), charger, tmp_path, interval=300)
    svc._charger_status = "charging"
    svc.target_soc = 80
    svc.reading = VehicleReading(soc=70)
    assert svc._interval() == 300
    svc.reading = VehicleReading(soc=79)
    assert svc._interval() == 60
    svc.poll_interval = 20
    assert svc._interval() == 20


def test_disabled_means_no_service():
    from app.settings import Settings
    from app.vehicle import create_vehicle_service

    assert create_vehicle_service(Settings(byd_enabled=False), FakeCharger(), lambda e: None) is None


def test_vehicle_provider_override():
    from app.settings import Settings
    from app.vehicle import create_vehicle_provider

    assert create_vehicle_provider(Settings(mock_mode=True)).name == "mock"
    assert create_vehicle_provider(Settings(mock_mode=True, vehicle_provider="byd")).name == "byd"
    assert create_vehicle_provider(Settings(mock_mode=False, vehicle_provider="mock")).name == "mock"


def test_real_car_with_mock_charger_never_follows_charger(tmp_path):
    from app.settings import Settings
    from app.vehicle import create_vehicle_service

    assert create_vehicle_service(Settings(byd_enabled=True, mock_mode=True, vehicle_provider="byd"), FakeCharger(), lambda e: None).follow_charger is False
    assert create_vehicle_service(Settings(byd_enabled=True, mock_mode=True), FakeCharger(), lambda e: None).follow_charger is True
    assert create_vehicle_service(Settings(byd_enabled=True, mock_mode=False), FakeCharger(), lambda e: None).follow_charger is True

    async def scenario():
        charger, prov = FakeCharger("idle"), FakeProvider(soc=95)
        svc, _ = make(prov, charger, tmp_path, interval=0.05)
        svc.follow_charger = False
        await svc.start()
        await svc.set_target(80)
        charger.set_status("charging")            # the *mock* charger "charges"
        await asyncio.sleep(0.4)
        assert prov.calls == ["idle"]              # no automatic (waking) polls
        assert charger.stops == 0                  # and no auto-stop
        await svc.stop()
    asyncio.run(scenario())
