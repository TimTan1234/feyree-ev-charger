import logging
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def wait_for(client, pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        st = client.get("/api/state").json()["state"]
        if pred(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"condition not met, last state: {st}")


def test_full_charging_cycle(client):
    cfg = client.get("/api/config").json()
    assert cfg["mock_mode"] is True and 32 in cfg["current_presets"]
    assert all(cfg["min_current"] <= a <= cfg["max_current"] for a in cfg["current_presets"])

    wait_for(client, lambda s: s["status"] == "plugged_in")
    assert client.post("/api/charge/current", json={"amps": 10}).status_code == 200
    assert client.post("/api/charge/start").json()["result"] == "sent"
    # double tap is idempotent
    assert client.post("/api/charge/start").json()["result"] == "ignored_duplicate"
    # opposite command inside debounce window is rejected
    r = client.post("/api/charge/stop")
    assert r.status_code == 429 and "retry_after" in r.json()

    st = wait_for(client, lambda s: s["status"] == "charging" and (s["power_kw"] or 0) > 2)
    assert 9 <= st["current_a"] <= 10.1
    assert st["current_limit_a"] == 10
    wait_for(client, lambda s: (s["session_energy_kwh"] or 0) > 0 and s["charge_duration_s"] > 0)

    time.sleep(1.05)
    assert client.post("/api/charge/stop").status_code == 200
    st = wait_for(client, lambda s: s["status"] == "stopped")  # DP 101 = stopusing
    assert st["session_energy_kwh"] > 0  # DP 112 only clears on unplug

    raw = client.get("/api/state").json()["raw"]["dps"]
    assert raw["101"] == "stopusing"
    assert raw["124"] == "CloseCharging" and raw["115"] == 10
    assert raw["18"] is False  # DP 18 switch is never written

    client.post("/api/mock/unplug")
    wait_for(client, lambda s: s["status"] == "idle" and s["session_energy_kwh"] == 0)


def test_start_stop_never_uses_dp18(client):
    from app.main import app as a

    provider = a.state.charger.provider
    sent = []
    orig = provider._send_dps

    async def spy(dps):
        sent.append(dict(dps))
        await orig(dps)

    provider._send_dps = spy
    try:
        wait_for(client, lambda s: s["status"] == "plugged_in")
        client.post("/api/charge/start")
        time.sleep(1.05)
        client.post("/api/charge/stop")
    finally:
        provider._send_dps = orig
    assert sent == [{"124": "OpenCharging"}, {"124": "CloseCharging"}]


def test_out_of_range_current(client):
    assert client.post("/api/charge/current", json={"amps": 40}).status_code == 400


def test_software_schedule_and_cancel(client):
    r = client.post("/api/charge/schedule", json={"delay_minutes": 30})
    assert r.status_code == 200 and r.json()["source"] == "software"
    assert client.get("/api/state").json()["state"]["schedule"]["active"] is True
    client.delete("/api/charge/schedule")
    assert client.get("/api/state").json()["state"]["schedule"]["active"] is False


def test_device_delay_strategy(client, monkeypatch):
    from app.main import app as a

    st = a.state.charger
    monkeypatch.setattr(st.settings, "delay_strategy", "auto")
    # 90 min isn't a whole hour -> software timer
    assert client.post("/api/charge/schedule", json={"delay_minutes": 90}).json()["source"] == "software"
    # 120 min -> written to delay_hours DP
    assert client.post("/api/charge/schedule", json={"delay_minutes": 120}).json()["source"] == "device"
    dp = st.provider.mapping.get("delay_hours").dp_id
    assert client.get("/api/state").json()["raw"]["dps"][dp] == 2
    client.delete("/api/charge/schedule")
    assert client.get("/api/state").json()["raw"]["dps"][dp] == 0


def test_duration_limit(client):
    assert client.post("/api/charge/duration-limit", json={"hours": 2}).status_code == 200
    st = client.get("/api/state").json()["state"]
    assert st["device_info"]["duration_limit_hours"] == 2
    assert client.post("/api/charge/duration-limit", json={"hours": 20}).status_code == 400


def test_mock_actions_and_ws(client):
    with client.websocket_connect("/ws") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and "mapping" in snap["data"]
        client.post("/api/mock/fault")
        for _ in range(50):
            msg = ws.receive_json()
            if msg["type"] == "state" and msg["data"]["status"] == "fault":
                break
        else:
            raise AssertionError("no fault state pushed")
    client.post("/api/mock/clear_fault")
    assert client.post("/api/mapping/reload").status_code == 200
    r = client.post("/api/reload")
    assert r.status_code == 200 and r.json()["tariff"]["currency"] == "RM"


def test_only_panel_refresh_wakes_charger(client, monkeypatch):
    refreshes = []
    monkeypatch.setattr(app.state.charger.provider, "request_refresh", lambda: refreshes.append(True))

    def ping(ws):
        ws.send_text("ping")
        for _ in range(50):  # state updates may arrive before the pong
            if ws.receive_json()["type"] == "pong":
                return
        pytest.fail("missing WebSocket pong")

    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        client.get("/api/health")
        client.get("/api/state")
        ping(ws)
        assert refreshes == []
        ws.send_text("refresh")
        ping(ws)
        assert refreshes == [True]


def test_cost_in_state(client):
    wait_for(client, lambda s: s["status"] == "plugged_in")
    client.post("/api/charge/start")
    st = wait_for(client, lambda s: s["cost"]["session"]["kwh"] > 0)
    c = st["cost"]
    assert c["enabled"] and c["currency"] == "RM" and c["period"] in ("peak", "offpeak")
    assert c["session"]["cost"] > 0
    assert client.get("/api/config").json()["tariff"]["total_rate_sen"]["peak"] > 0


def test_api_token(client, monkeypatch):
    monkeypatch.setattr(app.state.charger.settings, "api_token", "s3cret")
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/config", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/api/health").json()["auth_required"] is True


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/ws?token=wrong", {"Authorization": "bEaReR s3cret"}),
        ("/ws?token=s3cret", {}),
    ],
)
def test_ws_token_accepted(client, monkeypatch, path, headers):
    monkeypatch.setattr(app.state.charger.settings, "api_token", "s3cret")
    with client.websocket_connect(path, headers=headers) as ws:
        assert ws.receive_json()["type"] == "snapshot"


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/ws?token=s3cret", {"Authorization": "Bearer wrong"}),
        ("/ws", {}),
    ],
)
def test_ws_token_rejected(client, monkeypatch, path, headers):
    monkeypatch.setattr(app.state.charger.settings, "api_token", "s3cret")
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(path, headers=headers) as ws:
            ws.receive_json()
    assert exc.value.code == 4401


def test_non_ascii_token_returns_401(client, monkeypatch):
    monkeypatch.setattr(app.state.charger.settings, "api_token", "s3cret")
    assert client.get("/api/config", params={"token": "tökén-ü"}).status_code == 401


def test_uvicorn_logs_mask_query_tokens(client, monkeypatch, caplog):
    access = logging.getLogger("uvicorn.access")
    error = logging.getLogger("uvicorn.error")
    for logger in (access, error):
        monkeypatch.setattr(logger, "propagate", True)
        caplog.set_level(logging.INFO, logger=logger.name)

    access.info('%s - "%s %s HTTP/%s" %d', "test", "GET", "/api/config?token=rest-secret", "1.1", 200)
    error.info('%s - "WebSocket %s" [accepted]', "test", "/ws?token=ws-secret&other=1")
    assert 'GET /api/config?token=*** HTTP/1.1' in caplog.text
    assert 'WebSocket /ws?token=***&other=1' in caplog.text
    assert "rest-secret" not in caplog.text and "ws-secret" not in caplog.text


def test_vehicle_mock_end_to_end(client):
    from app.main import app as a

    st = a.state.charger
    v = client.get("/api/vehicle").json()
    assert v["enabled"] and v["provider"] == "mock" and v["name"] == "BYD M6"
    wait_for(client, lambda s: s["status"] == "plugged_in")
    assert client.get("/api/vehicle").json()["polling"]["mode"] == "active"

    assert client.put("/api/vehicle/target", json={"target_soc": 80}).status_code == 200
    assert client.put("/api/vehicle/target", json={"target_soc": 20}).status_code == 422
    client.post("/api/charge/start")
    wait_for(client, lambda s: s["status"] == "charging")

    st.vehicle.provider.soc = 81.0          # pretend the car reached 81 %
    time.sleep(1.1)                         # refresh cooldown (1 s in tests)
    r = client.post("/api/vehicle/refresh")
    assert r.status_code == 200, r.text
    st_ = wait_for(client, lambda s: s["status"] == "stopped")
    assert client.get("/api/state").json()["raw"]["dps"]["124"] == "CloseCharging"
    veh = client.get("/api/vehicle").json()
    assert veh["auto_stop"]["target"] == 80 and veh["reading"]["soc"] >= 80
    assert client.post("/api/vehicle/refresh").status_code == 429  # cooldown
    client.put("/api/vehicle/target", json={"target_soc": None})


def test_charge_timer_api(client):
    r = client.put("/api/charge/timer", json={"minutes": 120})
    assert r.status_code == 200 and r.json()["target_s"] == 7200
    assert client.get("/api/charge/timer").json()["active"] is True
    assert client.put("/api/charge/timer", json={"minutes": 0}).status_code == 422
    assert client.put("/api/charge/timer", json={"minutes": None}).json()["active"] is False
