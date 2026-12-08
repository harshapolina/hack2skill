from time import time
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from agents.coordinator import build_plan
from api.field import signature
from api.main import create_app
from api.missions import Mission
from core.config import Settings
from core.models import Point
from core.seed import scenario
from services.providers import Providers

KEY = {"X-Operator-Key": "test-live-key"}


def client(monkeypatch):
    operations = Mock()
    provider = SimpleNamespace(
        operations=operations,
        geocoder=SimpleNamespace(geocode=lambda address: {"address": address, "point": Point(lat=17.46, lon=78.42)}),
        weather=lambda points: [{"temperature": 28, "condition": "Cloudy", "source": "Google Weather API"}],
        fleet=list,
        inventory=list,
    )
    monkeypatch.setattr("api.main.Providers", lambda *args: provider)
    return TestClient(create_app(Settings(False, KEY["X-Operator-Key"], "test-scheduler", "test", ""))), operations


def test_live_setup_requires_operator_and_links_vehicle(monkeypatch):
    http, operations = client(monkeypatch)
    assert http.get("/api/live/field").status_code == 401
    assert http.get("/api/live/field", headers=KEY).status_code == 200
    assert http.get("/driver").status_code == 200
    location = http.post("/api/live/location", headers=KEY, json={"address": "Hyderabad shelter"}).json()
    assert location["point"]["lat"] == 17.46
    assert location["weather"]["temperature"] == 28
    depot = http.post(
        "/api/live/warehouses",
        headers=KEY,
        json={"id": "depot-1", "address": "Hyderabad depot", "name": "Depot", "stock": {"Water": 40}},
    )
    assert depot.status_code == 200, depot.text
    operations.create_warehouse.assert_called_once()
    assert http.post("/api/live/vehicles", headers=KEY, json={"id": "van-01", "capacity": 40}).status_code == 200
    operations.register_vehicle.assert_called_once_with("van-01", 40)
    link = http.post("/api/live/vehicles/van-01/driver-link", headers=KEY, json={}).json()
    token = link["path"].split("#")[1]
    sample = {"location": {"lat": 17.45, "lon": 78.39}, "accuracy_m": 35, "observed_at": time()}
    assert (
        http.post(
            "/api/live/gps", headers={"X-Driver-Token": token.replace("van-01", "van-02")}, json=sample
        ).status_code
        == 401
    )
    expired = int(time()) - 1
    expired_token = f"van-01.{expired}.{signature(KEY['X-Operator-Key'], 'van-01', expired)}"
    assert http.post("/api/live/gps", headers={"X-Driver-Token": expired_token}, json=sample).status_code == 401
    gps = http.post("/api/live/gps", headers={"X-Driver-Token": token}, json=sample)
    assert gps.status_code == 200 and gps.json()["vehicle"] == "van-01"
    assert operations.record_position.call_args.args[0] == "van-01"
    assert (
        http.post(
            "/api/live/gps", headers={"X-Driver-Token": token}, json={**sample, "observed_at": time() - 120}
        ).status_code
        == 422
    )
    operations.record_position.assert_called_once()


def test_mock_mode_rejects_live_writes():
    http = TestClient(create_app(Settings(True, "reliefnet-demo", "", "", "")))
    assert (
        http.post(
            "/api/live/vehicles", headers={"X-Operator-Key": "reliefnet-demo"}, json={"id": "demo-van", "capacity": 40}
        ).status_code
        == 409
    )


def test_operator_handoff_records_delivery_once(monkeypatch):
    http, operations = client(monkeypatch)
    local = Providers(True)
    requests = scenario()
    mission = Mission(http.app.state.providers, requests, *build_plan(local, requests, [], False))
    mission.orders[0] = mission.orders[0].model_copy(update={"status": "dispatched"})
    http.app.state.missions["test-mission"] = mission
    endpoint = f"/api/missions/test-mission/orders/{mission.orders[0].id}/handoff"
    body = {"revision": 1, "confirmed": True}
    assert http.post(endpoint, json=body).status_code == 401
    result = http.post(endpoint, headers=KEY, json=body)
    assert result.status_code == 200, result.text
    assert result.json()["orders"][0]["status"] == "delivered"
    assert http.post(endpoint, headers=KEY, json=body).status_code == 409
    operations.confirm_delivery.assert_called_once()
