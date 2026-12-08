"""Stores: in-memory for the demo, Firestore for Google live mode (see services/cloud.py)."""

from threading import Lock
from typing import Protocol

from core.matching import reserve_stock
from core.models import Hazard, Order, Point, Vehicle, Warehouse
from core.seed import DemoProviders

from .cloud import FirestoreOperations


class Store(Protocol):
    """What every store offers the planner: fleet, stock and a transactional order commit."""

    def fleet(self) -> list[Vehicle]:
        """Read all fleet records."""
        ...

    def inventory(self) -> list[Warehouse]:
        """Read warehouse stock records."""
        ...

    def commit_order(self, order: Order, actor: str) -> None:
        """Reserve stock and vehicle capacity for an approved order."""
        ...


class FieldStore(Store, Protocol):
    """A live store (SQLite or Firestore) that also keeps field records, hazards and handoffs."""

    def list_hazards(self) -> list[Hazard]:
        """Read the shared hazard registry."""
        ...

    def save_hazard(self, hazard: Hazard) -> None:
        """Persist one shared hazard."""
        ...

    def create_warehouse(self, warehouse: Warehouse) -> None:
        """Create a depot without overwriting an existing one."""
        ...

    def register_vehicle(self, identifier: str, capacity: int) -> None:
        """Register a vehicle that waits for its first GPS fix."""
        ...

    def require_vehicle(self, identifier: str) -> None:
        """Raise KeyError unless the vehicle is registered."""
        ...

    def record_position(self, identifier: str, position: Point, observed: int) -> None:
        """Store a newer GPS fix."""
        ...

    def save_review(self, order: Order) -> None:
        """Persist an order that now needs review."""
        ...

    def confirm_delivery(self, order: Order) -> None:
        """Record a verified handoff and free the vehicle."""
        ...


class MockStore:
    """In-memory seeded store for the demo, guarded by a lock."""

    def __init__(self) -> None:
        demo = DemoProviders()
        self.trucks = {row.id: row for row in demo.fleet()}
        self.depots = {row.id: row for row in demo.inventory()}
        self.orders: dict[str, Order] = {}
        self.lock = Lock()

    def fleet(self) -> list[Vehicle]:
        """Read all fleet records."""
        with self.lock:
            return list(self.trucks.values())

    def inventory(self) -> list[Warehouse]:
        """Read warehouse stock records."""
        with self.lock:
            return list(self.depots.values())

    def commit_order(self, order: Order, actor: str) -> None:  # noqa: ARG002 - demo orders need no approver record
        """Reserve stock and vehicle capacity for an approved order."""
        with self.lock:
            if order.id in self.orders:
                return
            allocation = order.assignment
            vehicle = self.trucks[allocation.vehicle.id]
            if not vehicle.available or vehicle.capacity < sum(allocation.items.values()):
                raise ValueError("Vehicle no longer available.")
            depot = self.depots[allocation.warehouse.id]
            stock = reserve_stock(depot.stock, allocation.items)
            self.depots[depot.id] = depot.model_copy(update={"stock": stock})
            self.trucks[vehicle.id] = vehicle.model_copy(update={"available": False})
            self.orders[order.id] = order

    def arrive(self, order: Order) -> None:
        """Return a simulated vehicle to service at the destination."""
        with self.lock:
            vehicle = self.trucks[order.assignment.vehicle.id]
            arrived = {"available": True, "location": order.assignment.request.location}
            self.trucks[vehicle.id] = vehicle.model_copy(update=arrived)


class RealStore(FirestoreOperations):
    """Google live mode store: transactional Firestore stock and order records (see ``services/cloud.py``)."""
