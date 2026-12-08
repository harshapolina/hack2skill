"""Weather & Hazard agent: current conditions per shelter, and advisory zones for severe rain or storms."""

from time import time

from core.models import Hazard, Point, ReliefRequest
from services.providers import Providers

ADVISORY_HALF_WIDTH = .0009
ADVISORY_LIFETIME_SECONDS = 600

SEVERE_TYPES = {"HEAVY_RAIN", "HEAVY_RAIN_SHOWERS", "THUNDERSTORM", "HEAVY_THUNDERSTORM"}


def observe(provider: Providers, requests: list[ReliefRequest]) -> dict[str, dict]:
    """Fetch conditions for each unique relief request."""
    readings = provider.weather([request.location for request in requests])
    return dict(zip((request.id for request in requests), readings, strict=True))


def describe(readings: dict[str, dict]) -> str:
    """Summarise weather readings and their source for the activity log."""
    if not readings:
        return "Weather feed unavailable."
    first = next(iter(readings.values()))
    temperature = "" if first.get("temperature") is None else f", {first['temperature']} °C"
    return (f"{first.get('source', 'Weather')}: {first.get('condition', 'Unknown')}{temperature} "
            f"across {len(readings)} site(s).")


def advisory_zones(requests: list[ReliefRequest], readings: dict[str, dict]) -> list[Hazard]:
    """Create review areas from explicitly severe weather observations."""
    zones = []
    for request in requests:
        if readings.get(request.id, {}).get("type") not in SEVERE_TYPES:
            continue
        center = request.location
        delta = ADVISORY_HALF_WIDTH
        corners = [Point(lat=max(-90, min(90, center.lat + y * delta)),
                         lon=(center.lon + x * delta + 180) % 360 - 180)
                   for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        identifier = f"weather-{center.lat:.5f}-{center.lon:.5f}"
        zones.append(Hazard(id=identifier, center=center, radius_m=150, polygon=corners,
                            weather_advisory=True, expires_at=int(time()) + ADVISORY_LIFETIME_SECONDS))
    return zones
