"""Hazard geometry: does a route touch a flood zone or advisory area, and which route avoids them all."""

from itertools import pairwise
from math import cos, hypot, radians
from time import time

from .limits import DESTINATION_ADVISORY_M, METRES_PER_DEGREE
from .models import Hazard, Point, Route

XY = tuple[float, float]


def distance(a: Point, b: Point) -> float:
    """Approximate ground distance in metres (equirectangular, accurate at city scale)."""
    delta = (a.lon - b.lon + 180) % 360 - 180
    return hypot(delta * cos(radians((a.lat + b.lat) / 2)), a.lat - b.lat) * METRES_PER_DEGREE


def _advisory_at_destination(hazard: Hazard, destination: Point | None) -> bool:
    """Treat a compact weather advisory around the shelter itself as local weather, not a road closure."""
    if not hazard.weather_advisory or destination is None:
        return False
    if hazard.polygon:
        return all(distance(vertex, destination) <= DESTINATION_ADVISORY_M for vertex in hazard.polygon)
    return distance(hazard.center, destination) + hazard.radius_m <= DESTINATION_ADVISORY_M


def _project(point: Point, origin: Point) -> XY:
    """Project a point to metres east and north of the origin."""
    delta = (point.lon - origin.lon + 180) % 360 - 180
    return delta * METRES_PER_DEGREE * cos(radians(origin.lat)), (point.lat - origin.lat) * METRES_PER_DEGREE


def _inside(point: XY, edges: list[tuple[XY, XY]]) -> bool:
    """Ray-casting point-in-polygon test."""
    x, y = point
    crossings = sum((y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1
                    for (x1, y1), (x2, y2) in edges)
    return crossings % 2 == 1


def _side(p: XY, q: XY, r: XY) -> float:
    """Signed area telling which side of the line p→q the point r lies on."""
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _crosses(a: XY, b: XY, c: XY, d: XY) -> bool:
    """Check whether segment a→b touches segment c→d."""
    overlap = all(max(min(a[i], b[i]), min(c[i], d[i])) <= min(max(a[i], b[i]), max(c[i], d[i])) for i in (0, 1))
    return overlap and _side(a, b, c) * _side(a, b, d) <= 0 and _side(c, d, a) * _side(c, d, b) <= 0


def _enters_polygon(route: list[XY], vertices: list[XY]) -> bool:
    """Check whether a projected route has a point inside, or a leg crossing, the polygon."""
    edges = list(zip(vertices, vertices[1:] + vertices[:1], strict=True))
    return (any(_inside(point, edges) for point in route)
            or any(_crosses(a, b, c, d) for a, b in pairwise(route) for c, d in edges))


def _passes_within(route: list[XY], radius_m: float) -> bool:
    """Check whether any leg of a projected route passes within the radius of the origin."""
    for (x, y), (end_x, end_y) in list(pairwise(route)) or [(point, point) for point in route[:1]]:
        dx, dy = end_x - x, end_y - y
        length_sq = dx * dx + dy * dy
        t = min(1, max(0, -(x * dx + y * dy) / length_sq)) if length_sq else 0
        if hypot(x + t * dx, y + t * dy) <= radius_m:
            return True
    return False


def intersects(path: list[Point], hazard: Hazard, destination: Point | None = None) -> bool:
    """Return True when the route enters or crosses an active hazard zone."""
    if (hazard.expires_at is not None and hazard.expires_at <= time()) or _advisory_at_destination(hazard, destination):
        return False
    route = [_project(point, hazard.center) for point in path]
    if hazard.polygon:
        return _enters_polygon(route, [_project(vertex, hazard.center) for vertex in hazard.polygon])
    return _passes_within(route, hazard.radius_m)


def select_route(routes: list[Route], hazards: list[Hazard], destination: Point | None = None) -> Route | None:
    """Pick the fastest route that avoids every active hazard, or None when all are blocked."""
    return min((route for route in routes if not any(intersects(route.path, zone, destination) for zone in hazards)),
               key=lambda route: route.seconds, default=None)
