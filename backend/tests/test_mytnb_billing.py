import asyncio

from fastapi.testclient import TestClient
from mytnb.models import AccountUsage

from app.main import app
from app.mytnb_billing import MyTNBBilling
from app.settings import Settings


def test_mock_billing_accepts_read_only_bearer(monkeypatch):
    settings = Settings(mock_mode=True, mytnb_enabled=True, api_token="charger", mytnb_api_token="bills")
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    with TestClient(app) as client:
        assert client.get("/api/mytnb/billing").status_code == 401
        assert client.get("/api/mytnb/billing?token=bills").status_code == 401
        assert client.get("/api/config", headers={"Authorization": "Bearer bills"}).status_code == 401
        response = client.get("/api/mytnb/billing", headers={"Authorization": "Bearer bills"})
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        payload = response.json()
        assert payload["source"] == "mock" and payload["status"] == "ready"
        assert payload["reading"]["current_cost_rm"] == 152.40
        assert "account_number" not in payload["reading"]
        assert client.get("/api/mytnb/billing", headers={"Authorization": "Bearer charger"}).status_code == 200


def test_missing_auth_configuration_does_not_start_real_polling():
    billing = MyTNBBilling(Settings(
        mock_mode=False, mytnb_enabled=True, api_token="", mytnb_email="test@example.com",
        mytnb_password="placeholder", mytnb_account_number="0000",
    ))
    billing.start()
    assert billing.snapshot.status == "configuration_required"
    assert billing.snapshot.reading is None


def test_read_bill_uses_current_cycle_metrics(monkeypatch):
    def metric(key, value):
        return {"Key": key, "Title": "", "SubTitle": "", "Value": value, "ValueUnit": ""}

    class StubClient:
        async def get_account_usage_smart(self, account, *, is_owner):
            assert account == "00001234" and not is_owner
            return AccountUsage.from_api_response({"OtherUsageMetrics": {
                "CurrentCycleStartDate": "28/11/2026",
                "Usage": [metric("CURRENTUSAGE", "1,256.8")],
                "Cost": [metric("CURRENTCOST", "409.10"), metric("PROJECTEDCOST", "N/A")],
            }})

    async def login(email, password, *, timeout):
        assert email == "test@example.com" and password == "placeholder"
        return StubClient()

    monkeypatch.setattr("app.mytnb_billing.MyTNBClient.login", login)
    service = MyTNBBilling(Settings(
        mock_mode=False, mytnb_email="test@example.com", mytnb_password="placeholder",
        mytnb_account_number="00001234", mytnb_account_is_owner=False,
    ))
    reading = asyncio.run(service._read_bill())
    assert reading.current_cost_rm == 409.10
    assert reading.current_usage_kwh == 1256.8
    assert reading.projected_cost_rm is None
    assert reading.cycle_start_date.isoformat() == "2026-11-28"
