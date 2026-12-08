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


def test_autopilot_dispatches_safe_orders_without_waiting(monkeypatch):
    monkeypatch.delenv("REQUIRE_SIGN_IN", raising=False)
    test = TestClient(create_app(Settings(True, "reliefnet-demo", "scheduler", "", "")))
    assert test.post("/api/autopilot", json={"enabled": True}).json() == {"autopilot": True}
    assert test.get("/api/config").json()["autopilot"] is True
    mission = test.post("/api/requests", json={"text": "25 people need medicine and food.",
                                               "location": {"lat": 17.401, "lon": 78.556}}).json()
    assert mission["orders"] and all(order["status"] == "dispatched" for order in mission["orders"])
    assert mission["orders"][0]["timeline"][-1]["event"].startswith("Autopilot approved")
    assert any("Autopilot on" in step for step in mission["reasoning"][-1]["steps"])
    test.post("/api/autopilot", json={"enabled": False})
    manual = test.post("/api/demo", json={}).json()
    assert all(order["status"] == "awaiting_approval" for order in manual["orders"])
