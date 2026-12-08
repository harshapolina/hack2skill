"""The final safety gate every order passes before dispatch, whether a person or autopilot approves it."""

from .hazards import intersects
from .models import Hazard, Order


def check(order: Order, hazards: list[Hazard]) -> None:
    """Reject plans that violate any boundary before dispatch."""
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
