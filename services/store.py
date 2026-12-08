from threading import Lock
from typing import Protocol

from core.matching import reserve_stock
from core.models import Order, Vehicle, Warehouse
from core.seed import DemoProviders

from .cloud import FirestoreOperations


class Store(Protocol):
    def fleet(self) -> list[Vehicle]:
        """Read all fleet records."""
        ...
    def inventory(self) -> list[Warehouse]:
        """Read warehouse stock records."""
        ...
    def commit_order(self, order: Order, actor: str) -> None:
        """Reserve stock and vehicle capacity for an approved order."""
        ...


class MockStore:
    def __init__(self):
        demo = DemoProviders()
        self.trucks = {row.id: row for row in demo.fleet()}
        self.depots = {row.id: row for row in demo.inventory()}
        self.orders = {}
        self.lock = Lock()

    def fleet(self) -> list[Vehicle]:
        """Read all fleet records."""
        with self.lock:
            return list(self.trucks.values())

    def inventory(self) -> list[Warehouse]:
        """Read warehouse stock records."""
        with self.lock:
            return list(self.depots.values())

    def commit_order(self, order: Order, actor: str) -> None:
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
            self.trucks[vehicle.id] = vehicle.model_copy(update={"available": True, "location": order.assignment.request.location})


class RealStore(FirestoreOperations):
    """Use transactional Firestore stock and order records."""
