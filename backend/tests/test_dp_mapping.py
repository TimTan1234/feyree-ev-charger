from pathlib import Path

from app.dp_mapping import DpMapping, format_duration, parse_duration
from app.models import ChargerState, ChargerStatus

MAPPING = DpMapping.load(Path(__file__).resolve().parents[2] / "config" / "dp_mapping.yaml")


def test_scaling_matches_confirmed_samples():
    d = MAPPING.decode({"102": 2389, "110": 397, "25": 4035, "109": 70, "112": 123, "105": 160})
    assert (d["power_kw"], d["energy_session_kwh"], d["current_a"]) == (7.0, 12.3, 16.0)
    assert d["voltage_a"] == 238.9
    assert d["temperature"] == 39.7
    assert d["energy_once_kwh"] == 40.35


def test_status_priority():
    base = ChargerState(connected=True)
    assert MAPPING.build_state({"101": "no_connet"}, base).status == ChargerStatus.IDLE
    assert MAPPING.build_state({"101": "charing"}, base).status == ChargerStatus.CHARGING  # firmware typo
    assert MAPPING.build_state({"101": "wait_charing"}, base).status == ChargerStatus.WAITING
    # unknown DP101 value -> falls back to work_state
    assert MAPPING.build_state({"101": "??", "3": "charger_insert"}, base).status == ChargerStatus.PLUGGED_IN
    # fault bitmap wins
    st = MAPPING.build_state({"101": "charing", "10": 4}, base)
    assert st.status == ChargerStatus.FAULT and st.faults == ["err_temp"]
    # warn_* bits only -> warning, not fault
    st = MAPPING.build_state({"101": "charing", "10": 0b1000}, base)
    assert st.status == ChargerStatus.CHARGING and st.warnings == ["warn_a_uvp"] and st.faults == []
    # disconnected -> offline
    assert MAPPING.build_state({"101": "charing"}, ChargerState()).status == ChargerStatus.OFFLINE


def test_encode_clamps_current():
    f = MAPPING.fields["current_limit_a"]
    assert MAPPING.encode("current_limit_a", 99) == ("115", int(f.max))
    assert MAPPING.encode("current_limit_a", 1) == ("115", int(f.min))


def test_duration_roundtrip():
    assert parse_duration("01:02:03") == 3723
    assert format_duration(3723) == "01:02:03"
    st = MAPPING.build_state({"120": "00:10:00"}, ChargerState(connected=True))
    assert st.charge_duration_s == 600


def test_composite_entries_expand_and_extras_go_to_device_info():
    from app.dp_mapping import DpMapping as M

    m = M.from_dict({"dps": {
        "x": {"dp_id": None},
        "log": {"start_time_dp": "127", "mode_dp": "128"},
        "sw_version": {"dp_id": "126", "type": "string"},
    }})
    assert m.get("x") is None
    assert m.fields["log.start_time"].dp_id == "127"
    st = m.build_state({"127": "26-11-06 20:08:43", "126": "1.2.3"}, ChargerState(connected=True))
    assert st.device_info == {"log.start_time": "26-11-06 20:08:43", "sw_version": "1.2.3"}


def test_every_device_state_enum_is_mapped():
    from app.models import ChargerStatus as S

    vm = MAPPING.fields["device_state"].value_map
    assert vm["error"] == "fault" and vm["stopusing"] == "stopped"
    assert MAPPING.build_state({"101": "stopusing"}, ChargerState(connected=True)).status == ChargerStatus.STOPPED
    for raw in ["no_connet", "connect", "charing", "wait_rfid", "finish", "wait_charing", "error", "stopusing"]:
        assert vm[raw] in S._value2member_map_


def test_no_start_stop_without_dp124():
    import asyncio

    import pytest

    from app.providers import UnsupportedError
    from app.providers.mock import MockChargerProvider
    from app.settings import Settings

    m = DpMapping.from_dict({"dps": {"switch": {"dp_id": "18", "type": "bool", "access": "rw"}}})
    p = MockChargerProvider(Settings(), m)
    p.state.connected = True
    with pytest.raises(UnsupportedError):
        asyncio.run(p.start_charging())


def test_presets_from_yaml():
    assert MAPPING.current_presets  # current_limit_a.presets
