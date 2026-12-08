"""Keyless APIs for small, non-commercial deployments: Open-Meteo weather, Nominatim addresses and OSRM roads."""

from threading import Lock
from time import monotonic, sleep
from typing import Any, Hashable

import httpx

from core.models import Assignment, Place, Point, Route, WeatherReading, without_repeats

WEATHER = "https://api.open-meteo.com/v1/forecast"
GEOCODER = "https://nominatim.openstreetmap.org/search"
ROUTER = "https://routing.openstreetmap.de/routed-car/route/v1/driving/"
MAX_CACHED_RESPONSES = 128
MIN_ROUTE_POINTS = 2
HTTP_BAD_REQUEST = 400
ADDRESS_CACHE_S = 86400
"""Addresses rarely move: cache a geocoded place for a day."""
WEATHER_CACHE_S = 300
ROUTE_CACHE_S = 300
NO_ROUTE_CODES = {"NoRoute", "NoSegment"}
"""OSRM answers that mean "no road connects these points", which is a valid empty result, not a failure."""
THUNDER_CODES = {95, 96, 99}
WEATHER_LABELS = {
    0: "Clear",
    1: "Cloudy",
    2: "Cloudy",
    3: "Cloudy",
    **dict.fromkeys((51, 53, 55, 56, 57, 61, 63, 66, 67, 80, 81), "Rain or showers"),
    **dict.fromkeys((65, 82), "Heavy rain"),
    **dict.fromkeys(THUNDER_CODES, "Thunderstorm"),
}
ADVISORY_TYPES = {65: "HEAVY_RAIN", 82: "HEAVY_RAIN", **dict.fromkeys(THUNDER_CODES, "THUNDERSTORM")}


class PublicData:
    """Open-Meteo, Nominatim and OSRM behind one polite, rate-limited, cached client."""

    def __init__(self, client: httpx.Client | None = None, *, minimum_interval: float = 1.1) -> None:
        self.client = client or httpx.Client(timeout=8, headers={"User-Agent": "ReliefNet-Hackathon/1.0"})
        self.minimum_interval = minimum_interval
        self.gates = {name: Lock() for name in ("address", "route", "weather")}
        self.last = dict.fromkeys(self.gates, float("-inf"))
        self.cache: dict[str, dict[Hashable, tuple[float, Any]]] = {}

    def query(self, kind: str, key: Hashable, ttl: int, url: str, params: dict[str, Any]) -> Any:
        """Fetch and cache one rate-limited public provider response."""
        with self.gates[kind]:
            bucket = self.cache.setdefault(kind, {})
            now = monotonic()
            if key in bucket and bucket[key][0] > now:
                return bucket[key][1]
            sleep(max(0, self.minimum_interval - (now - self.last[kind])))
            self.last[kind] = monotonic()
            response = self.client.get(url, params=params)
            if kind == "route" and response.status_code == HTTP_BAD_REQUEST:
                error = response.json()
                if error.get("code") in NO_ROUTE_CODES:
                    return error
            response.raise_for_status()
            data = response.json()
            if len(bucket) >= MAX_CACHED_RESPONSES:
                bucket.pop(next(iter(bucket)))
            bucket[key] = (monotonic() + ttl, data)
            return data

    def geocode(self, address: str) -> Place:
        """Resolve an explicitly submitted public place or address."""
        key = " ".join(address.casefold().split())
        rows = self.query("address", key, ADDRESS_CACHE_S, GEOCODER, {"q": address, "format": "jsonv2", "limit": 1})
        if not isinstance(rows, list) or not rows:
            raise ValueError("Address not found. Add the city, state and PIN code or use a known public landmark.")
        row = rows[0]
        return {
            "address": row["display_name"],
            "point": Point(lat=row["lat"], lon=row["lon"]),
            "source": "OpenStreetMap Nominatim",
        }

    def weather(self, points: list[Point]) -> list[WeatherReading]:
        """Fetch current weather estimates for all requested points."""
        if not points:
            return []
        coords = tuple((round(point.lat, 3), round(point.lon, 3)) for point in points)
        body = self.query(
            "weather",
            coords,
            WEATHER_CACHE_S,
            WEATHER,
            {
                "latitude": ",".join(str(lat) for lat, _ in coords),
                "longitude": ",".join(str(lon) for _, lon in coords),
                "current": "temperature_2m,weather_code,precipitation",
                "timezone": "UTC",
            },
        )
        readings = body if isinstance(body, list) else [body]
        result: list[WeatherReading] = []
        for row in readings:
            current = row["current"]
            code = current["weather_code"]
            rain = current["precipitation"]
            kind = ADVISORY_TYPES.get(code)
            condition = WEATHER_LABELS.get(code, f"Weather code {code}")
            result.append(
                {
                    "temperature": current["temperature_2m"],
                    "condition": condition,
                    "precipitation": rain,
                    "time": current["time"],
                    "type": kind,
                    "source": "Open-Meteo",
                }
            )
        if len(result) != len(points):
            raise ValueError("Weather provider returned incomplete location data.")
        return result

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return actual road geometry through the warehouse pickup stop."""
        path = [assignment.vehicle.location, assignment.warehouse.location, assignment.request.location]
        points = without_repeats(path)
        if len(points) < MIN_ROUTE_POINTS:
            return [Route(path=path, meters=0, seconds=0, source="Same location")]
        coords = ";".join(f"{point.lon:.5f},{point.lat:.5f}" for point in points)
        data = self.query(
            "route",
            coords,
            ROUTE_CACHE_S,
            ROUTER + coords,
            {"alternatives": "true", "overview": "full", "geometries": "geojson", "steps": "false"},
        )
        if data.get("code") in NO_ROUTE_CODES:
            return []
        if data.get("code") != "Ok":
            raise ValueError("Routing provider did not return a usable response.")
        return [
            Route(
                path=[Point(lon=lon, lat=lat) for lon, lat in row["geometry"]["coordinates"]],
                meters=round(row["distance"]),
                seconds=round(row["duration"]),
                source="OSRM · OpenStreetMap",
            )
            for row in data["routes"]
        ]
