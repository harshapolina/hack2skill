from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings


def test_dashboard_opens_without_sign_in_by_default(monkeypatch):
    monkeypatch.delenv("REQUIRE_SIGN_IN", raising=False)
    test = TestClient(create_app(Settings(True, "reliefnet-demo", "scheduler", "", "")))
    assert test.get("/api/config").json()["signIn"] is False
    assert test.get("/api/auth/me").json()["user"]["name"] == "Operations team"
    mission = test.post("/api/demo", json={})
    assert mission.status_code == 200
    order = mission.json()["orders"][0]
    approved = test.post(f"/api/missions/{mission.json()['id']}/orders/{order['id']}/approve",
                         json={"revision": mission.json()["revision"], "confirmed": True})
    assert approved.status_code == 200
