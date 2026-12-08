import pytest
from pydantic import ValidationError

from core.config import Settings
from core.hazards import intersects, select_route
from core.matching import match, reserve_stock
from core.models import Hazard, Order, Point, ReliefRequest, Scenario, Vehicle, Warehouse
from core.safety import check
from core.seed import DEPOT, FLOOD, A, B, DemoProviders, scenario


def test_split_and_exact_fit():
    request = scenario()[0].model_copy(update={"quantities": {"Water": 20}, "items": ["Water"]})
    warehouses = [Warehouse(id=str(i), name=str(i), location=DEPOT, stock={"Water": 10}) for i in range(2)]
    fleet = [Vehicle(id=str(i), location=DEPOT, capacity=10, available=True) for i in range(2)]
    assignments, missing = match([request], warehouses, fleet)
    assert not missing
    assert [row.items for row in assignments] == [{"Water": 10}, {"Water": 10}]
    assert len({row.warehouse.id for row in assignments}) == 2
    assert len({row.vehicle.id for row in assignments}) == 2
    assert warehouses[0].stock == {"Water": 10}
    for insufficient in (fleet[:1], []):
        assigned, skipped = match([request], warehouses, insufficient)
        assert not assigned and skipped == [request.id]


def test_failed_matching_leaves_stock_for_other_requests():
    provider = DemoProviders()
    large = scenario()[0].model_copy(update={"people": 100000})
    small = scenario()[1]
    assigned, missing = match([large, small], provider.inventory(), provider.fleet())
    assert missing == [large.id]
    assert assigned[0].request.id == small.id


def test_polygon_circle_and_route_preference():
    provider = DemoProviders()
    assigned, _ = match(scenario(), provider.inventory(), provider.fleet())
    first = provider.routes(assigned[0])
    assert intersects(first[0].path, FLOOD)
    assert intersects([FLOOD.center, FLOOD.center], FLOOD)
    assert not intersects(first[1].path, FLOOD)
    circle = Hazard(id="circle", center=A, radius_m=30)
    assert intersects([DEPOT, A], circle)
    assert not intersects([DEPOT, B], circle)
    assert select_route(first, [FLOOD]) == first[1]
    assert select_route(first, [Hazard(id="closed", center=A, radius_m=200)]) is None


def test_safety_and_stock_invariants():
    provider = DemoProviders()
    assigned, _ = match(scenario(), provider.inventory(), provider.fleet())
    assignment = assigned[0]
    order = Order(id="order", assignment=assignment, route=provider.routes(assignment)[0], status="awaiting_approval")
    check(order, [])
    for candidate, hazards in [
        (order, [FLOOD]),
        (order.model_copy(update={"route": None}), []),
        (order.model_copy(update={"assignment": assignment.model_copy(update={"items": {"Water": 0}})}), []),
        (order.model_copy(update={"assignment": assignment.model_copy(update={"items": {"Water": 1000}})}), []),
        (order.model_copy(update={"assignment": assignment.model_copy(update={"items": {"Fuel": 1}})}), []),
    ]:
        with pytest.raises(ValueError):
            check(candidate, hazards)
    assert reserve_stock({"Water": 10, "Food": 2}, {"Water": 10}) == {"Water": 0, "Food": 2}
    with pytest.raises(ValueError):
        reserve_stock({"Water": 10}, {"Water": 11})


def test_models_and_mock_configuration(monkeypatch):
    monkeypatch.setenv("USE_MOCKS", "true")
    assert Settings.from_env().mocks
    with pytest.raises(ValidationError):
        Point(lat=91, lon=0)
    base = scenario()[0].model_dump()
    for changes in ({"people": 0}, {"items": ["Water", "Water"]}, {"quantities": {"Water": 1}}):
        with pytest.raises(ValidationError):
            ReliefRequest.model_validate({**base, **changes})
    with pytest.raises(ValidationError):
        Scenario(requests=[scenario()[0], scenario()[0]])
