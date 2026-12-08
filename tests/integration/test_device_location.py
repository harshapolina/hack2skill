import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings
from core.models import Point
from core.region import in_service_area, nearby_depots
from core.seed import DemoProviders
from services.demo_live import HyderabadGeocoder, HyderabadWeather

UPPAL_GATE = {"lat": 17.401, "lon": 78.556}
LB_NAGAR_SHELTER = {"lat": 17.350, "lon": 78.548}


def client():
    test = TestClient(create_app(Settings(True, "reliefnet-demo", "scheduler", "", "")))
    assert (
        test.post(
            "/api/auth/login", json={"email": "operator@reliefnet.demo", "password": "ReliefNet-2026"}
        ).status_code
        == 200
    )
    return test


def test_service_area_and_nearest_depots():
    assert in_service_area(Point(**UPPAL_GATE))
    assert not in_service_area(Point(lat=12.97, lon=77.59))  # Bengaluru
    ranked = nearby_depots(DemoProviders().inventory(), Point(**UPPAL_GATE))
    assert ranked[0][0].id == "uppal"
    assert [meters for _, meters in ranked] == sorted(meters for _, meters in ranked)
    assert all(meters <= 20000 for _, meters in ranked)


@pytest.mark.parametrize("location,depot", [(UPPAL_GATE, "uppal"), (LB_NAGAR_SHELTER, "lb-nagar")])
def test_device_location_request_uses_nearest_depot(location, depot):
    with client() as test:
        response = test.post("/api/requests", json={"text": "40 people need water and food.", "location": location})
        assert response.status_code == 200, response.text
        mission = response.json()
        assert mission["requests"][0]["location"] == location
        assert {order["assignment"]["warehouse"]["id"] for order in mission["orders"]} == {depot}
        inventory_trace = next(row["detail"] for row in mission["activity"] if row["agent"] == "Inventory")
        assert inventory_trace.startswith("Nearest stocked depots:")


def test_device_outside_hyderabad_is_rejected():
    with client() as test:
        response = test.post(
            "/api/requests", json={"text": "40 people need water.", "location": {"lat": 12.97, "lon": 77.59}}
        )
        assert response.status_code == 422
        assert "Hyderabad" in response.json()["detail"]


class FailingPublic:
    def weather(self, points):
        raise OSError("network down")


class FarAwayPublic:
    def geocode(self, address):
        return {"point": Point(lat=12.97, lon=77.59), "address": address}


def test_live_weather_falls_back_and_geocoder_stays_in_hyderabad():
    readings = HyderabadWeather(FailingPublic()).weather([Point(**UPPAL_GATE)])
    assert readings[0]["source"] == "Simulation (Open-Meteo unavailable)"
    with pytest.raises(ValueError, match="Hyderabad"):
        HyderabadGeocoder(FarAwayPublic()).geocode("Some street")
    assert HyderabadGeocoder(None).geocode("Ward 4")["point"].lat == 17.46
