from time import time

import httpx
from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings
from core.seed import FLOOD
from services.local_store import LocalStore
from services.providers import PublicProviders
from services.public_data import PublicData


def test_keyless_live_request_to_handoff(tmp_path, monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        host = request.url.host
        if host == "nominatim.openstreetmap.org":
            is_depot = "depot" in request.url.params["q"]
            assert request.url.params["format"] == "jsonv2"
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "17.44" if is_depot else "17.46",
                        "lon": "78.38" if is_depot else "78.42",
                        "display_name": request.url.params["q"],
                    }
                ],
            )
        if host == "api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 28,
                        "weather_code": 65,
                        "precipitation": 8,
                        "time": "2026-12-08T08:00",
                    }
                },
            )
        assert host == "routing.openstreetmap.de"
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {"distance": 4910.2, "duration": 841, "geometry": {"coordinates": [[78.38, 17.44], [78.42, 17.46]]}}
                ],
            },
        )

    db_path = tmp_path / "field.sqlite3"
    operator = {"X-Operator-Key": "operator-for-keyless-test"}
    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        provider = PublicProviders(db_path, PublicData(transport, minimum_interval=0))
        monkeypatch.setattr("api.main.PublicProviders", lambda _: provider)
        settings = Settings(False, operator["X-Operator-Key"], "", "", "", public=True)
        with TestClient(create_app(settings)) as app:
            assert app.get("/healthz").json()["mode"] == "public"
            assert app.get("/api/live/field", headers=operator).json()["vehicles"] == []
            depot = {"id": "depot", "name": "Depot", "address": "Public depot, Hyderabad", "stock": {"Food packs": 100}}
            assert app.post("/api/live/warehouses", headers=operator, json=depot).status_code == 200
            assert app.post("/api/live/warehouses", headers=operator, json=depot).status_code == 409
            assert (
                app.post("/api/live/vehicles", headers=operator, json={"id": "van", "capacity": 80}).status_code == 200
            )
            link = app.post("/api/live/vehicles/van/driver-link", headers=operator, json={}).json()
            gps = {"location": {"lat": 17.44, "lon": 78.38}, "observed_at": time(), "accuracy_m": 15}
            driver = {"X-Driver-Token": link["path"].split("#")[1]}
            assert app.post("/api/live/gps", headers=driver, json=gps).status_code == 200
            assert app.post("/api/live/gps", headers=driver, json=gps).status_code == 409
            payload = {"address": "Public shelter, Hyderabad"}
            location = app.post("/api/live/location", headers=operator, json=payload).json()
            assert location["weather"]["source"] == "Open-Meteo"
            response = app.post("/api/requests", headers=operator, json={**payload, "text": "30 people need food"})
            assert response.status_code == 200, response.text
            mission = response.json()
            assert mission["hazards"][0]["weather_advisory"]
            order = mission["orders"][0]
            assert order["assignment"]["items"] == {"Food packs": 60}
            assert order["route"]["meters"] == 4910
            assert order["route"]["source"] == "OSRM · OpenStreetMap"
            prefix = f"/api/missions/{mission['id']}/orders/{order['id']}"
            approved = app.post(
                prefix + "/approve", headers=operator, json={"revision": mission["revision"], "confirmed": True}
            )
            assert approved.status_code == 200, approved.text
            assert provider.fleet()[0].available is False
            finished = app.post(
                prefix + "/handoff", headers=operator, json={"revision": approved.json()["revision"], "confirmed": True}
            )
            assert finished.status_code == 200, finished.text
            assert finished.json()["orders"][0]["status"] == "delivered"
            reopened = LocalStore(db_path)
            assert reopened.inventory()[0].stock == {"Food packs": 40}
            assert reopened.fleet()[0].available
    assert len([request for request in requests if request.url.host == "api.open-meteo.com"]) == 1


def test_live_flood_drill_is_key_protected_and_isolated(tmp_path, monkeypatch):
    class NoNetwork:
        def __getattr__(self, name):
            raise AssertionError(f"Flood drill accessed the live {name} provider")

    provider = PublicProviders(tmp_path / "isolated.sqlite3", NoNetwork())
    monkeypatch.setattr("api.main.PublicProviders", lambda _: provider)
    key = {"X-Operator-Key": "private-operator-test-key"}
    settings = Settings(False, key["X-Operator-Key"], "", "", "", public=True)
    with TestClient(create_app(settings)) as app:
        assert app.post("/api/simulate/flood", json={}).status_code == 401
        assert app.post("/api/demo", headers=key, json={}).status_code == 409
        drill = app.post("/api/simulate/flood", headers=key, json={})
        assert drill.status_code == 200, drill.text
        assert drill.json()["simulation"]
        assert drill.json()["affected"]
        assert provider.operations.list_hazards() == []
    provider.operations.save_hazard(FLOOD)
    assert LocalStore(tmp_path / "isolated.sqlite3").list_hazards() == [FLOOD]


def test_google_mode_can_open_flood_drill_without_cloud_calls(monkeypatch):
    from services.providers import Providers

    live = Providers(True)
    monkeypatch.setattr("api.main.Providers", lambda *args: live)
    key = {"X-Operator-Key": "private-operator-test-key"}
    with TestClient(create_app(Settings(False, key["X-Operator-Key"], "", "", ""))) as app:
        assert app.post("/api/simulate/flood", json={}).status_code == 401
        assert app.post("/api/demo", headers=key, json={}).status_code == 409
        drill = app.post("/api/simulate/flood", headers=key, json={}).json()
        assert drill["simulation"] and drill["affected"]
