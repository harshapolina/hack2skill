"""Dispatch agent: commits an approved order (stock, vehicle, outbox) only after the safety gate passes."""

from core.models import Hazard, Order
from core.safety import check
from services.store import Store


def approve(order: Order, hazards: list[Hazard], actor: str, operations: Store | None = None) -> Order:
    """Validate an approved order and commit it through the supplied store."""
    if order.status != "awaiting_approval":
        raise ValueError("This order is not awaiting approval.")
    check(order, hazards)
    approved = order.model_copy(update={"status": "dispatched"})
    if operations is not None:
        operations.commit_order(approved, actor)
    return approved
