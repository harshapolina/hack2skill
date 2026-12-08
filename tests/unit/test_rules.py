"""Edge cases for the pure rules in core/: geometry, freshness, quantities, service area, stock and the safety gates."""

from time import time

import pytest

from core.hazards import distance, intersects, select_route
from core.limits import GPS_MAX_AGE_S, METRES_PER_DEGREE, VEHICLE_DRIFT_M, gps_is_fresh
from core.matching import match, reserve_stock
from core.models import Assignment, Hazard, Order, Point, ReliefRequest, Route, Vehicle, Warehouse, without_repeats
from core.quantities import supply_quantities
from core.region import NEARBY_DEPOT_RADIUS_M, in_service_area, nearby_depots
from core.safety import confirm_unchanged

DEPOT = Point(lat=17.44, lon=78.38)
SHELTER = Point(lat=17.46, lon=78.42)
NOW = 1_800_000_000


def route(*points: Point, seconds: int = 600) -> Route:
    return Route(path=list(points), seconds=seconds, meters=5000, source="test")


def square(center: Point, half: float) -> list[Point]:
    return [
        Point(lat=center.lat - half, lon=center.lon - half),
        Point(lat=center.lat - half, lon=center.lon + half),
        Point(lat=center.lat + half, lon=center.lon + half),
        Point(lat=center.lat + half, lon=center.lon - half),
    ]


# ---------- geometry ----------


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([], []),
        ([DEPOT], [DEPOT]),
        ([DEPOT, DEPOT, SHELTER], [DEPOT, SHELTER]),
        ([DEPOT, SHELTER, DEPOT], [DEPOT, SHELTER, DEPOT]),  # a return trip is not a repeat
    ],
    ids=["empty", "single", "consecutive-duplicate", "revisit-kept"],
)
def test_without_repeats_drops_only_consecutive_duplicates(points, expected):
    assert without_repeats(points) == expected


def test_distance_is_symmetric_zero_on_itself_and_metric_along_a_meridian():
    assert distance(DEPOT, DEPOT) == 0
    assert distance(DEPOT, SHELTER) == pytest.approx(distance(SHELTER, DEPOT))
    one_degree_north = Point(lat=DEPOT.lat + 1, lon=DEPOT.lon)
    assert distance(DEPOT, one_degree_north) == pytest.approx(METRES_PER_DEGREE)


def test_distance_wraps_across_the_antimeridian():
    west, east = Point(lat=0, lon=179.99), Point(lat=0, lon=-179.99)
    assert distance(west, east) == pytest.approx(0.02 * METRES_PER_DEGREE, rel=1e-3)


def test_expired_hazards_never_block_a_route():
    expired = Hazard(id="old", center=SHELTER, radius_m=500, expires_at=int(time()) - 1)
    active = expired.model_copy(update={"expires_at": int(time()) + 600})
    assert not intersects([DEPOT, SHELTER], expired)
    assert intersects([DEPOT, SHELTER], active)


def test_a_leg_crossing_a_polygon_is_caught_even_with_no_point_inside():
    middle = Point(lat=(DEPOT.lat + SHELTER.lat) / 2, lon=(DEPOT.lon + SHELTER.lon) / 2)
    zone = Hazard(id="bridge", center=middle, radius_m=100, polygon=square(middle, 0.002))
    assert intersects([DEPOT, SHELTER], zone)
    detour = [DEPOT, Point(lat=17.48, lon=78.38), Point(lat=17.48, lon=78.42), SHELTER]
    assert not intersects(detour, zone)


def test_a_circle_blocks_legs_that_pass_within_its_radius():
    middle = Point(lat=(DEPOT.lat + SHELTER.lat) / 2, lon=(DEPOT.lon + SHELTER.lon) / 2)
    beside = Point(lat=middle.lat + 0.001, lon=middle.lon)
    assert intersects([DEPOT, SHELTER], Hazard(id="near", center=beside, radius_m=300))
    assert not intersects([DEPOT, SHELTER], Hazard(id="far", center=beside, radius_m=50))


def test_a_compact_weather_advisory_at_the_shelter_is_local_weather_not_a_closure():
    advisory = Hazard(id="rain", center=SHELTER, radius_m=150, polygon=square(SHELTER, 0.0009), weather_advisory=True)
    assert not intersects([DEPOT, SHELTER], advisory, destination=SHELTER)
    assert intersects([DEPOT, SHELTER], advisory)  # elsewhere on the trip it still blocks
    closure = advisory.model_copy(update={"weather_advisory": False})
    assert intersects([DEPOT, SHELTER], closure, destination=SHELTER)


def test_select_route_takes_the_fastest_safe_alternative_or_none():
    bridge = Hazard(id="bridge", center=Point(lat=17.45, lon=78.40), radius_m=400)
    direct = route(DEPOT, SHELTER, seconds=600)
    detour = route(DEPOT, Point(lat=17.48, lon=78.38), Point(lat=17.48, lon=78.42), SHELTER, seconds=900)
    slower = detour.model_copy(update={"seconds": 1200})
    assert select_route([direct, slower, detour], [bridge]) == detour
    assert select_route([direct, detour], []) == direct
    assert select_route([direct], [bridge]) is None
    assert select_route([], []) is None


# ---------- limits, quantities and the service area ----------


@pytest.mark.parametrize(
    ("updated_at", "fresh"),
    [
        (None, False),
        (NOW, True),
        (NOW - GPS_MAX_AGE_S, True),
        (NOW - GPS_MAX_AGE_S - 1, False),
        (NOW + 5, False),  # a fix from the future means a broken device clock
    ],
    ids=["never", "now", "oldest-allowed", "too-old", "future"],
)
def test_gps_freshness_boundaries(updated_at, fresh):
    assert gps_is_fresh(updated_at, NOW) is fresh


@pytest.mark.parametrize(
    ("people", "items", "expected"),
    [
        (10, ["Water", "Food packs", "Blankets"], {"Water": 30, "Food packs": 20, "Blankets": 10}),
        (1, ["Hygiene kits", "Medicine"], {"Hygiene kits": 1, "Medicine": 1}),
        (4, ["Hygiene kits"], {"Hygiene kits": 1}),
        (5, ["Hygiene kits"], {"Hygiene kits": 2}),
        (20, ["Medicine kits"], {"Medicine kits": 2}),
        (21, ["Medicine"], {"Medicine": 3}),
        (7, ["Tarpaulins"], {"Tarpaulins": 7}),  # unknown items default to one per person
        (3, ["WATER"], {"WATER": 9}),  # catalog lookup ignores case, the label is kept
    ],
)
def test_supply_quantities_round_up_to_cover_everyone(people, items, expected):
    assert supply_quantities(people, items) == expected


@pytest.mark.parametrize(
    ("point", "inside"),
    [
        (Point(lat=17.385, lon=78.4867), True),  # Koti, central Hyderabad
        (Point(lat=17.24, lon=78.43), True),  # Shamshabad
        (Point(lat=17.20, lon=78.20), True),  # corner of the box
        (Point(lat=12.97, lon=77.59), False),  # Bengaluru
        (Point(lat=17.40, lon=78.80), False),  # just east of the box
    ],
)
def test_service_area(point, inside):
    assert in_service_area(point) is inside


def test_nearby_depots_rank_by_distance_and_fall_back_to_all():
    near = Warehouse(id="near", name="Near", location=DEPOT, stock={"Water": 1})
    far = Warehouse(id="far", name="Far", location=Point(lat=17.24, lon=78.43), stock={"Water": 1})
    ranked = nearby_depots([far, near], SHELTER)
    assert [depot.id for depot, _ in ranked] == ["near"]
    assert ranked[0][1] < NEARBY_DEPOT_RADIUS_M
    fallback = nearby_depots([far], SHELTER)
    assert [depot.id for depot, _ in fallback] == ["far"]


def test_reserve_stock_returns_a_new_mapping_and_never_goes_negative():
    stock = {"Water": 10, "Food packs": 5}
    assert reserve_stock(stock, {"Water": 4}) == {"Water": 6, "Food packs": 5}
    assert stock == {"Water": 10, "Food packs": 5}
    with pytest.raises(ValueError, match="Stock changed"):
        reserve_stock(stock, {"Medicine": 1})


# ---------- matching ----------


def request(identifier: str, people: int, priority: str = "HIGH", location: Point = SHELTER) -> ReliefRequest:
    return ReliefRequest(
        id=identifier, name=identifier, location=location, people=people, items=["Water"], priority=priority
    )


def test_matching_prefers_the_shortest_trip_that_carries_the_whole_load():
    depot = Warehouse(id="d", name="Depot", location=DEPOT, stock={"Water": 100})
    near = Vehicle(id="near", location=DEPOT, capacity=30, available=True)
    far = Vehicle(id="far", location=Point(lat=17.30, lon=78.30), capacity=30, available=True)
    small = Vehicle(id="small", location=DEPOT, capacity=10, available=True)
    busy = Vehicle(id="busy", location=DEPOT, capacity=500, available=False)
    assignments, unmatched = match([request("r", 10)], [depot], [far, small, near, busy])
    assert unmatched == []
    assert [row.vehicle.id for row in assignments] == ["near"]
    why = assignments[0].why
    assert why is not None and why.candidates[0].chosen and why.candidates[0].completes
    assert all(candidate.vehicle != "busy" for candidate in why.candidates)


def test_matching_never_hands_one_vehicle_to_two_requests():
    depot = Warehouse(id="d", name="Depot", location=DEPOT, stock={"Water": 100})
    only = Vehicle(id="only", location=DEPOT, capacity=100, available=True)
    assignments, unmatched = match([request("first", 5), request("second", 5)], [depot], [only])
    assert [row.request.id for row in assignments] == ["first"]
    assert unmatched == ["second"]


# ---------- the commit-time gate shared by SQLite and Firestore ----------


def committed_order() -> Order:
    vehicle = Vehicle(id="van", location=DEPOT, capacity=50, available=True, updated_at=NOW)
    depot = Warehouse(id="d", name="Depot", location=DEPOT, stock={"Water": 100})
    assignment = Assignment(request=request("r", 10), vehicle=vehicle, warehouse=depot, items={"Water": 30})
    return Order(id="o", assignment=assignment, route=route(DEPOT, SHELTER), status="awaiting_approval")


def test_confirm_unchanged_passes_when_records_match_the_plan():
    order = committed_order()
    confirm_unchanged(order, order.assignment.vehicle, DEPOT, NOW)


@pytest.mark.parametrize(
    ("changes", "depot", "message"),
    [
        ({"available": False}, DEPOT, "Vehicle"),
        ({"capacity": 10}, DEPOT, "Vehicle"),
        ({"updated_at": NOW - GPS_MAX_AGE_S - 1}, DEPOT, "Vehicle"),
        ({"location": Point(lat=DEPOT.lat + 2 * VEHICLE_DRIFT_M / METRES_PER_DEGREE, lon=DEPOT.lon)}, DEPOT, "Vehicle"),
        ({}, Point(lat=17.0, lon=78.0), "Warehouse"),
    ],
    ids=["busy", "too-small", "stale-gps", "drifted", "depot-moved"],
)
def test_confirm_unchanged_refuses_records_that_moved_on(changes, depot, message):
    order = committed_order()
    stored = order.assignment.vehicle.model_copy(update=changes)
    with pytest.raises(ValueError, match=message):
        confirm_unchanged(order, stored, depot, NOW)
