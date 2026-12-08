"""Google Maps Platform adapter: Weather, Geocoding and Routes, with bounded timeouts and caching."""

import os
from threading import Lock
from time import monotonic

import httpx

from core.models import Assignment, Point, Route

WEATHER_CACHE_S = 300
MAX_CACHED_POINTS = 256


class GoogleMaps:
    """Google Weather, Geocoding and Routes APIs over one HTTP client, with the key sent as a header."""

    def __init__(self, key: str | None = None, client: httpx.Client | None = None) -> None:
        self.key = key or os.environ["GOOGLE_MAPS_API_KEY"]
        self.client = client or httpx.Client(timeout=10)
        self.cache: dict[tuple[float, float], tuple[float, dict]] = {}
        self.lock = Lock()

    def _headers(self, **extra: str) -> dict[str, str]:
        """Send the key in a header so it never appears in a URL or access log."""
        return {"X-Goog-Api-Key": self.key, **extra}

    def weather(self, points: list[Point]) -> list[dict]:
        """Retrieve and cache Google weather conditions for the selected points."""
        readings = []
        for point in points:
            cache_key = (round(point.lat, 3), round(point.lon, 3))
            with self.lock:
                entry = self.cache.get(cache_key)
            if entry and entry[0] > monotonic():
                readings.append(entry[1])
                continue
            response = self.client.get("https://weather.googleapis.com/v1/currentConditions:lookup",
                                       params={"location.latitude": point.lat, "location.longitude": point.lon},
                                       headers=self._headers())
            response.raise_for_status()
            body = response.json()
            reading = {"temperature": body.get("temperature", {}).get("degrees"),
                       "condition": body.get("weatherCondition", {}).get("description", {}).get("text", "Unavailable"),
                       "type": body.get("weatherCondition", {}).get("type"),
                       "source": "Google Weather API"}
            with self.lock:
                if len(self.cache) >= MAX_CACHED_POINTS:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[cache_key] = monotonic() + WEATHER_CACHE_S, reading
            readings.append(reading)
        return readings

    def geocode(self, address: str) -> dict:
        """Resolve an address through Google Geocoding."""
        response = self.client.get("https://maps.googleapis.com/maps/api/geocode/json",
                                   params={"address": address, "key": self.key})
        response.raise_for_status()
        body = response.json()
        if body.get("status") != "OK" or not body["results"]:
            raise ValueError("Geocoding did not find a matching location.")
        result = body["results"][0]
        location = result["geometry"]["location"]
        return {"point": Point(lat=location["lat"], lon=location["lng"]), "address": result["formatted_address"]}

    def routes(self, assignment: Assignment) -> list[Route]:
        """Request Google road routes for both the pickup and delivery legs."""
        origin = assignment.vehicle.location
        warehouse = assignment.warehouse.location
        destination = assignment.request.location
        # Alternatives are requested on each leg because Google does not return
        # alternate routes for requests containing intermediate waypoints.
        inbound = self._leg(origin, warehouse) if origin != warehouse else [None]
        outbound = self._leg(warehouse, destination)
        return [Route(path=(first.path + second.path[1:]) if first else second.path,
                      seconds=(first.seconds if first else 0) + second.seconds,
                      meters=(first.meters if first else 0) + second.meters, source="Google Routes API")
                for first in inbound for second in outbound]

    def _leg(self, origin: Point, destination: Point) -> list[Route]:
        """Ask Google Routes for alternatives between two points."""
        def waypoint(point: Point) -> dict:
            return {"location": {"latLng": {"latitude": point.lat, "longitude": point.lon}}}

        response = self.client.post("https://routes.googleapis.com/directions/v2:computeRoutes",
                                    json={"origin": waypoint(origin), "destination": waypoint(destination),
                                          "travelMode": "DRIVE", "computeAlternativeRoutes": True,
                                          "polylineQuality": "HIGH_QUALITY", "polylineEncoding": "GEO_JSON_LINESTRING"},
                                    headers=self._headers(**{"X-Goog-FieldMask":
                                        "routes.duration,routes.distanceMeters,routes.polyline.geoJsonLinestring"}))
        response.raise_for_status()
        return [Route(path=[Point(lon=lon, lat=lat) for lon, lat in row["polyline"]["geoJsonLinestring"]["coordinates"]],
                      seconds=int(float(row["duration"].removesuffix("s"))), meters=row.get("distanceMeters", 0),
                      source="Google Routes API") for row in response.json().get("routes", [])]
