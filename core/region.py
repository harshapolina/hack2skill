"""Hyderabad service area and nearby-depot selection."""

from .hazards import distance
from .models import Point, Warehouse

SERVICE_AREA = "Hyderabad"
# Greater Hyderabad bounding box, including Shamshabad and Kompally.
MIN_LAT, MAX_LAT = 17.20, 17.65
MIN_LON, MAX_LON = 78.20, 78.75
NEARBY_DEPOT_RADIUS_M = 20000


def in_service_area(point: Point) -> bool:
    """Check whether a location lies inside the Hyderabad service area."""
    return MIN_LAT <= point.lat <= MAX_LAT and MIN_LON <= point.lon <= MAX_LON


def nearby_depots(depots: list[Warehouse], target: Point,
                  radius_m: float = NEARBY_DEPOT_RADIUS_M) -> list[tuple[Warehouse, float]]:
    """Return depots within the radius, nearest first, or every depot if none is that close."""
    ranked = sorted(((depot, distance(depot.location, target)) for depot in depots), key=lambda row: row[1])
    close = [row for row in ranked if row[1] <= radius_m]
    return close or ranked
