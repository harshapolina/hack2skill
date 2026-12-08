"""The safety gates every order passes: before dispatch, and again inside the store transaction that commits it."""

from .hazards import distance, intersects
from .limits import VEHICLE_DRIFT_M, gps_is_fresh
from .models import Hazard, Order, Point, Vehicle


def check(order: Order, hazards: list[Hazard]) -> None:
    """Reject plans that violate any boundary before dispatch, whether a person or autopilot approves them."""
    assignment = order.assignment
    if order.route is None:
        raise ValueError("No route candidate is available.")
    if not assignment.items or any(count <= 0 for count in assignment.items.values()):
        raise ValueError("Order quantities must be positive.")
    if sum(assignment.items.values()) > assignment.vehicle.capacity:
        raise ValueError("Vehicle capacity is insufficient.")
    if any(assignment.warehouse.stock.get(item, 0) < count for item, count in assignment.items.items()):
        raise ValueError("Warehouse stock is insufficient.")
    if any(intersects(order.route.path, zone, assignment.request.location) for zone in hazards):
        raise ValueError("The route intersects a recorded hazard.")


def confirm_unchanged(order: Order, vehicle: Vehicle, depot_location: Point, now: float) -> None:
    """Refuse a commit when the stored vehicle or depot no longer matches the plan the operator approved.

    Live stores (SQLite and Firestore) call this inside their write transaction, so the check and the reservation
    see the same records.
    """
    assignment = order.assignment
    if (
        not vehicle.available
        or vehicle.capacity < sum(assignment.items.values())
        or not gps_is_fresh(vehicle.updated_at, now)
        or distance(vehicle.location, assignment.vehicle.location) > VEHICLE_DRIFT_M
    ):
        raise ValueError("Vehicle location or availability changed. Replan before approval.")
    if depot_location != assignment.warehouse.location:
        raise ValueError("Warehouse location changed. Replan before approval.")
