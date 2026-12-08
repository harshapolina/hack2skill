"""Weather & Hazard agent: current conditions per shelter, and advisory zones for severe rain or storms."""

from time import time

from core.models import Hazard, Point, ReliefRequest, WeatherReading
from services.providers import Providers

ADVISORY_HALF_WIDTH_DEG = 0.0009
"""Half the side of a square advisory zone around the shelter (about 100 m)."""
ADVISORY_RADIUS_M = 150
"""Radius used when the advisory is checked as a circle; covers the square's corners."""
ADVISORY_LIFETIME_S = 600
"""An advisory expires after ten minutes unless the next weather refresh renews it."""
SEVERE_TYPES = frozenset({"HEAVY_RAIN", "HEAVY_RAIN_SHOWERS", "THUNDERSTORM", "HEAVY_THUNDERSTORM"})
CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))

Readings = dict[str, WeatherReading]
"""Weather per relief request ID."""


def observe(provider: Providers, requests: list[ReliefRequest]) -> Readings:
    """Fetch conditions for each relief request, keyed by request ID."""
    readings = provider.weather([request.location for request in requests])
    return dict(zip((request.id for request in requests), readings, strict=True))


def describe(readings: Readings) -> str:
    """Summarise weather readings and their source for the activity log."""
    if not readings:
        return "Weather feed unavailable."
    first = next(iter(readings.values()))
    temperature = "" if first.get("temperature") is None else f", {first.get('temperature')} °C"
    return (
        f"{first.get('source', 'Weather')}: {first.get('condition', 'Unknown')}{temperature} "
        f"across {len(readings)} site(s)."
    )


def is_severe(reading: WeatherReading) -> bool:
    """Check whether a reading reports rain or storms severe enough to screen routes against."""
    return reading.get("type") in SEVERE_TYPES


def advisory_zone(center: Point, now: float) -> Hazard:
    """Build a short-lived square advisory zone around one shelter."""
    corners = [
        Point(
            lat=max(-90, min(90, center.lat + y * ADVISORY_HALF_WIDTH_DEG)),
            lon=(center.lon + x * ADVISORY_HALF_WIDTH_DEG + 180) % 360 - 180,
        )
        for x, y in CORNERS
    ]
    return Hazard(
        id=f"weather-{center.lat:.5f}-{center.lon:.5f}",
        center=center,
        radius_m=ADVISORY_RADIUS_M,
        polygon=corners,
        weather_advisory=True,
        expires_at=int(now) + ADVISORY_LIFETIME_S,
    )


def advisory_zones(requests: list[ReliefRequest], readings: Readings) -> list[Hazard]:
    """Create review areas from explicitly severe weather observations."""
    now = time()
    return [
        advisory_zone(request.location, now)
        for request in requests
        if is_severe(readings.get(request.id, WeatherReading()))
    ]
