from itertools import pairwise
from math import cos, hypot, radians
from time import time

from .models import Hazard, Point, Route


def distance(a: Point, b: Point) -> float:
    """Approximate ground distance in metres (equirectangular, accurate at city scale)."""
    delta = (a.lon - b.lon + 180) % 360 - 180
    return hypot(delta * cos(radians((a.lat + b.lat) / 2)), a.lat - b.lat) * 111195


def _advisory_at_destination(hazard: Hazard, destination: Point | None) -> bool:
    """A compact weather advisory around the destination itself is not a confirmed road closure."""
    if not hazard.weather_advisory or destination is None:
        return False
    if hazard.polygon:
        return all(distance(vertex, destination) <= 200 for vertex in hazard.polygon)
    return distance(hazard.center, destination) + hazard.radius_m <= 200


def intersects(path: list[Point], hazard: Hazard, destination: Point | None = None) -> bool:
    """Return True when the route enters or crosses an active hazard zone."""
    if (hazard.expires_at is not None and hazard.expires_at <= time()) or _advisory_at_destination(hazard, destination):
        return False
    def project(point):
        delta = (point.lon - hazard.center.lon + 180) % 360 - 180
        return delta * 111195 * cos(radians(hazard.center.lat)), (point.lat - hazard.center.lat) * 111195

    if hazard.polygon:
        vertices = [project(vertex) for vertex in hazard.polygon]
        route = [project(point) for point in path]
        edges = list(zip(vertices, vertices[1:] + vertices[:1], strict=True))

        def inside(point):
            x, y = point
            return sum((y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1
                       for (x1, y1), (x2, y2) in edges) % 2 == 1

        def crosses(a, b, c, d):
            def side(p, q, r):
                return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
            overlap = all(max(min(a[i], b[i]), min(c[i], d[i])) <= min(max(a[i], b[i]), max(c[i], d[i]))
                          for i in (0, 1))
            return overlap and side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0

        return any(inside(point) for point in route) or any(crosses(a, b, c, d)
            for a, b in pairwise(route) for c, d in edges)

    for start, end in list(pairwise(path)) or [(point, point) for point in path[:1]]:
        x, y = project(start)
        end_x, end_y = project(end)
        dx, dy = end_x - x, end_y - y
        sq = dx * dx + dy * dy
        t = min(1, max(0, -(x * dx + y * dy) / sq)) if sq else 0
        if hypot(x + t * dx, y + t * dy) <= hazard.radius_m:
            return True
    return False


def select_route(routes: list[Route], hazards: list[Hazard], destination: Point | None = None) -> Route | None:
    return min((route for route in routes if not any(intersects(route.path, zone, destination) for zone in hazards)),
               key=lambda route: route.seconds, default=None)
