import json

import httpx
import pytest

from core.matching import match
from core.seed import DemoProviders, scenario
from services.geocoding import RealGeocoder
from services.maps import GoogleMaps
from services.reasoning import MockReasoning


def test_maps_request_contracts_and_cache():
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.host == "weather.googleapis.com":
            assert request.headers["X-Goog-Api-Key"] == "test-only"
            assert request.url.params["location.latitude"] == "17.46"
            return httpx.Response(
                200,
                json={
                    "temperature": {"degrees": 26},
                    "weatherCondition": {"type": "HEAVY_RAIN", "description": {"text": "Heavy rain"}},
                },
            )
        if request.url.host == "maps.googleapis.com":
            assert request.url.params["address"] == "Ward 4"
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "results": [
                        {"formatted_address": "Ward 4", "geometry": {"location": {"lat": 17.46, "lng": 78.42}}}
                    ],
                },
            )
        data = json.loads(request.content)
        assert request.url.host == "routes.googleapis.com"
        assert data["polylineEncoding"] == "GEO_JSON_LINESTRING"
        assert data["computeAlternativeRoutes"]
        assert "routes.polyline.geoJsonLinestring" in request.headers["X-Goog-FieldMask"]
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "duration": "120s",
                        "distanceMeters": 900,
                        "polyline": {"geoJsonLinestring": {"coordinates": [[78.38, 17.44], [78.42, 17.46]]}},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        maps = GoogleMaps("test-only", client)
        geocode = RealGeocoder(maps)
        for _ in range(2):
            assert maps.weather([scenario()[0].location])[0]["type"] == "HEAVY_RAIN"
            assert geocode.geocode("Ward 4")["point"].lat == 17.46
        demo = DemoProviders()
        assignments, _ = match(scenario(), demo.inventory(), demo.fleet())
        routes = maps.routes(assignments[0])
        assert routes[0].seconds == 120 and routes[0].path[-1].lon == 78.42
        assert len(requests) == 3


@pytest.mark.asyncio
async def test_mock_reasoning_keeps_known_demand():
    service = MockReasoning()
    result = await service.extract("Location B has 20 people. Need water and food.")
    assert result.people == 20
    assert result.items == ["Water", "Food packs"]
    assert "1 order" in await service.explain([("MEDIUM", 40, "awaiting_approval")])
