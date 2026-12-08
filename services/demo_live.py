
"""Real Hyderabad weather, roads and addresses for the seeded demo, with offline fallbacks."""

import logging
import os
from itertools import pairwise
from threading import Lock

from core.hazards import distance
from core.models import Assignment, Point, Route
from core.region import SERVICE_AREA, in_service_area
from core.seed import A, B, DemoProviders

from .public_data import PublicData

FALLBACK_SPEED_M_PER_S = 25000 / 3600  # 25 km/h average city speed in a disaster
ROAD_DETOUR_FACTOR = 1.3

_shared: PublicData | None = None
_shared_lock = Lock()

log = logging.getLogger("reliefnet")


def offline() -> bool:
    """Return True when external public APIs must not be called (tests, air-gapped demos)."""
    return os.getenv("RELIEFNET_OFFLINE", "").lower() in {"1", "true"}


def shared_public_data() -> PublicData:
    """Share one rate-limited, cached client across demo missions."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = PublicData()
        return _shared


class HyderabadWeather:
    """Live Open-Meteo conditions, falling back to the simulated reading if the feed fails."""

    def __init__(self, public: PublicData | None = None):
        self.public = public
        self.simulated = DemoProviders()

    def weather(self, points: list[Point]) -> list[dict]:
        """Return current weather for each point."""
        if self.public is None:
            return self.simulated.weather(points)
        try:
            return self.public.weather(points)
        except Exception:
            readings = self.simulated.weather(points)
            return [{**reading, "source": "Simulation (Open-Meteo unavailable)"} for reading in readings]


class HyderabadRoutes:
    """Scripted roads for the flood drill shelters, OSRM roads everywhere else."""

    def __init__(self, public: PublicData | None = None):
        self.public = public
        self.scripted = DemoProviders()

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return road alternatives for the assignment."""
        if assignment.warehouse.id == "west" and assignment.request.location in (A, B):
            return self.scripted.routes(assignment)
        if self.public is not None:
            try:
                found = self.public.routes(assignment)
                if found:
                    return found
            except Exception:
                log.warning("osrm_unavailable_using_straight_line")
        return [straight_line(assignment)]


def straight_line(assignment: Assignment) -> Route:
    """Estimate a route when no road network is reachable."""
    stops = [assignment.vehicle.location, assignment.warehouse.location, assignment.request.location]
    path = [point for index, point in enumerate(stops) if index == 0 or point != stops[index - 1]]
    if len(path) < 2:
        path = [path[0], path[0]]
    meters = round(sum(distance(a, b) for a, b in pairwise(path)) * ROAD_DETOUR_FACTOR)
    return Route(path=path, meters=meters, seconds=round(meters / FALLBACK_SPEED_M_PER_S),
                 source="Straight-line estimate")


class HyderabadGeocoder:
    """Resolve demo shelter names offline and any other address through OpenStreetMap, inside Hyderabad."""

    KNOWN = {"location a": A, "ward 4": A, "govt school shelter": A, "location b": B}

    def __init__(self, public: PublicData | None = None):
        self.public = public

    def geocode(self, address: str) -> dict:
        """Resolve an address to a point inside the service area."""
        known = self.KNOWN.get(address.casefold().strip())
        if known is not None:
            return {"point": known, "address": address}
        if self.public is None:
            raise ValueError("Offline locations: Ward 4, Location A, or Location B.")
        query = address if SERVICE_AREA.casefold() in address.casefold() else f"{address}, {SERVICE_AREA}, Telangana"
        resolved = self.public.geocode(query)
        if not in_service_area(resolved["point"]):
            raise ValueError(f"The address is outside the {SERVICE_AREA} service area.")
        return resolved
