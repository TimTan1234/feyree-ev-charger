import asyncio

from app.charge_timer import ChargeTimer
from app.models import ChargerState, ChargerStatus
from app.providers.base import DebounceError


class FakeCharger:
    def __init__(self, status="plugged_in"):
        self.state = ChargerState(connected=True, status=ChargerStatus(status))
        self.stops = 0
        self.debounce = False

    async def stop_charging(self):
        if self.debounce:
            self.debounce = False
            raise DebounceError("wait", retry_after=1)
        self.stops += 1
        self.state.status = ChargerStatus.STOPPED


def make(tmp_path, status="plugged_in"):
    c = FakeCharger(status)
    events = []
    return c, ChargeTimer(c, tmp_path / "t.json", events.append), events


def test_counts_only_charging_time_and_stops_once(tmp_path):
    async def run():
        c, t, events = make(tmp_path)
        t.set(120)                                     # 2 minutes
        await t.step(0); await t.step(100)             # plugged, not charging: nothing counted
        assert t.elapsed_s == 0
        c.state.status = ChargerStatus.CHARGING
        await t.step(100); await t.step(130); await t.step(160)
        assert t.elapsed_s == 60 and c.stops == 0
        c.state.status = ChargerStatus.PAUSED          # pause doesn't count
        await t.step(500)
        c.state.status = ChargerStatus.CHARGING
        await t.step(500); await t.step(530); await t.step(560)
        assert c.stops == 1 and c.state.status == ChargerStatus.STOPPED
        assert t.target_s is None and "2 分钟" in t.result["reason"]
        assert any(e["type"] == "log" and "定时停充" in e["data"]["message"] for e in events)
        await t.step(600)
        assert c.stops == 1
    asyncio.run(run())


def test_large_gaps_are_capped(tmp_path):
    async def run():
        c, t, _ = make(tmp_path, "charging")
        t.set(3600)
        await t.step(0); await t.step(10_000)          # host slept for hours
        assert t.elapsed_s == 30
    asyncio.run(run())


def test_armed_while_unplugged_survives_until_plug_then_unplug_cancels(tmp_path):
    async def run():
        c, t, _ = make(tmp_path, "idle")
        t.set(7200)
        await t.step(0); await t.step(10)
        assert t.target_s == 7200                       # arming before plugging in is fine
        c.state.status = ChargerStatus.PLUGGED_IN
        await t.step(20)
        c.state.status = ChargerStatus.IDLE             # unplugged
        await t.step(30)
        assert t.target_s is None
    asyncio.run(run())


def test_debounce_retry_and_persistence(tmp_path):
    async def run():
        c, t, _ = make(tmp_path, "charging")
        t.set(60)
        c.debounce = True
        await t.step(0); await t.step(30); await t.step(60)
        assert c.stops == 0 and t.target_s == 60        # relay debounce -> retry next tick
        await t.step(62)
        assert c.stops == 1
        t.set(5400)
        t2 = ChargeTimer(FakeCharger(), tmp_path / "t.json", lambda e: None)
        t2._load()
        assert t2.target_s == 5400
    asyncio.run(run())
