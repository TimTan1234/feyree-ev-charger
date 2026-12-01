from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.tariff import CostTracker, Tariff

KL = ZoneInfo("Asia/Kuala_Lumpur")
T = Tariff.load(Path(__file__).resolve().parents[2] / "config" / "tariff.yaml")


def ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=KL).timestamp()


@pytest.mark.parametrize(
    "when, period",
    [
        ("2026-12-01 13:59", "offpeak"),  # Tue
        ("2026-12-01 14:00", "peak"),
        ("2026-12-01 21:59", "peak"),
        ("2026-12-01 22:00", "offpeak"),
        ("2026-12-05 15:00", "offpeak"),  # Sat
        ("2026-12-06 15:00", "offpeak"),  # Sun
    ],
)
def test_periods(when, period):
    assert T.period_at(ts(when)) == period


def test_public_holiday_is_offpeak():
    t = Tariff.load(T.source)
    t.public_holidays = frozenset({date(2026, 12, 25)})  # Fri
    assert t.period_at(ts("2026-12-25 15:00")) == "offpeak"
    assert t.period_at(ts("2026-12-24 15:00")) == "peak"


def test_rates_le_1500():
    assert T.energy_rate_sen("peak") == 28.52
    assert T.energy_rate_sen("offpeak") == 24.43
    tax = 1 + T.tax_percent / 100
    assert T.total_rate_sen("peak", "2026-12") == pytest.approx((28.52 + 4.55 + 12.85 + 3.79) * tax)


def test_session_split_across_22h_and_reset_on_unplug():
    c = CostTracker(T)
    c.update(0.0, ts("2026-12-01 21:00"))
    c.update(2.0, ts("2026-12-01 21:50"))   # 2 kWh peak
    c.update(3.5, ts("2026-12-01 22:10"))   # 1.5 kWh off-peak
    snap = c.snapshot(ts("2026-12-01 22:10"))["session"]
    assert snap["by_period"]["peak"]["kwh"] == pytest.approx(2.0)
    assert snap["by_period"]["offpeak"]["kwh"] == pytest.approx(1.5)
    expected = (2.0 * T.total_rate_sen("peak", "2026-12") + 1.5 * T.total_rate_sen("offpeak", "2026-12")) / 100
    assert snap["cost"] == pytest.approx(expected, abs=1e-3)
    assert snap["estimated"] is False

    c.update(0.0, ts("2026-12-01 23:00"))   # unplug -> DP 112 reset
    assert c.snapshot()["session"]["kwh"] == 0


def test_restart_mid_session_is_flagged_estimated():
    c = CostTracker(T)
    c.update(5.0, ts("2026-12-01 23:00"))
    s = c.snapshot(ts("2026-12-01 23:00"))
    assert s["session"]["estimated"] is True and s["session"]["by_period"]["offpeak"]["kwh"] == 5.0
    assert s["next_period"] == "peak"


def test_afa_by_month_and_cross_month_session():
    assert T.afa_sen("2026-11") == 3.60 and T.afa_sen("2026-12") == 3.79
    assert T.afa_sen("2030-01") == T.afa_default_sen
    # matches the Dec 2026 bill: 28.52 + 4.55 + 12.85 + 3.79, plus SST
    tax = 1 + T.tax_percent / 100
    assert T.total_rate_sen("peak", "2026-12") == pytest.approx(49.71 * tax)
    assert T.total_rate_sen("offpeak", "2026-12") == pytest.approx(45.62 * tax)

    c = CostTracker(T)
    c.update(0.0, ts("2026-11-30 23:00"))
    c.update(1.0, ts("2026-11-30 23:59"))   # Nov AFA, off-peak
    c.update(2.0, ts("2026-12-01 00:30"))   # Dec AFA, off-peak
    s = c.snapshot(ts("2026-12-01 00:30"))["session"]
    expected = ((24.43 + 4.55 + 12.85 + 3.60) + (24.43 + 4.55 + 12.85 + 3.79)) / 100 * tax
    assert s["cost"] == pytest.approx(expected, abs=1e-4)
    assert s["by_period"]["offpeak"]["kwh"] == pytest.approx(2.0)


def test_christmas_2026_is_offpeak():
    assert T.period_at(ts("2026-12-25 15:00")) == "offpeak"  # Friday, public holiday
