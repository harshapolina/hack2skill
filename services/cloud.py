"""Google Cloud persistence: Firestore records and the Pub/Sub dispatch outbox."""

from time import time
from typing import Any

from core.hazards import distance
from core.limits import VEHICLE_DRIFT_M, gps_is_fresh
from core.matching import reserve_stock
from core.models import Hazard, Order, Point, Vehicle, Warehouse


class FirestoreOperations:
    """Firestore-backed fleet, stock, hazards and orders, with every dispatch committed in one transaction."""

    def __init__(self, project: str) -> None:
        from google.cloud import firestore
        self.firestore = firestore
        self.db = firestore.Client(project=project)

    def fleet(self) -> list[Vehicle]:
        """Load vehicle records from Firestore."""
        return [Vehicle.model_validate(row.to_dict()) for row in self.db.collection("fleet").stream(timeout=8)]

    def inventory(self) -> list[Warehouse]:
        """Load warehouse and stock records from Firestore."""
        return [Warehouse.model_validate(row.to_dict()) for row in self.db.collection("warehouses").stream(timeout=8)]

    def list_hazards(self) -> list[Hazard]:
        """Read the shared operational hazard registry."""
        return [Hazard.model_validate(row.to_dict()) for row in self.db.collection("hazards").stream(timeout=8)]

    def save_hazard(self, hazard: Hazard) -> None:
        """Persist one shared hazard using an encoded-safe document ID."""
        from hashlib import sha256
        key = sha256(hazard.id.encode()).hexdigest()
        self.db.collection("hazards").document(key).set(hazard.model_dump(mode="json"), timeout=8)

    def create_warehouse(self, warehouse: Warehouse) -> None:
        """Create a warehouse without overwriting an existing record."""
        from google.api_core.exceptions import AlreadyExists
        try:
            self.db.collection("warehouses").document(warehouse.id).create(warehouse.model_dump(mode="json"))
        except AlreadyExists:
            raise ValueError("This warehouse ID already exists. Use a new ID.") from None

    def register_vehicle(self, identifier: str, capacity: int) -> None:
        """Register a vehicle awaiting its first GPS fix."""
        from google.api_core.exceptions import AlreadyExists
        # Pending vehicles remain outside the usable fleet until a driver shares GPS.
        vehicle = self.db.collection("fleet").document(identifier)
        pending = self.db.collection("vehicle_registrations").document(identifier)
        if vehicle.get(timeout=8).exists:
            raise ValueError("This vehicle ID already exists.")
        try:
            pending.create({"capacity": capacity}, timeout=8)
        except AlreadyExists:
            raise ValueError("This vehicle ID already exists.") from None

    def require_vehicle(self, identifier: str) -> None:
        """Raise when the vehicle has no active or pending registration."""
        if not any(self.db.collection(collection).document(identifier).get(timeout=8).exists
                   for collection in ("vehicle_registrations", "fleet")):
            raise KeyError(identifier)

    def record_position(self, identifier: str, position: Point, observed: int) -> None:
        """Persist a newer vehicle position transactionally."""
        active = self.db.collection("fleet").document(identifier)
        pending = self.db.collection("vehicle_registrations").document(identifier)

        @self.firestore.transactional
        def write(transaction: Any) -> None:
            existing = active.get(transaction=transaction).to_dict()
            if existing:
                if observed <= (existing.get("updated_at") or 0):
                    raise ValueError("The fleet already has a newer GPS reading.")
                transaction.update(active, {"location": position.model_dump(), "updated_at": observed})
                return
            registration = pending.get(transaction=transaction).to_dict()
            if not registration:
                raise KeyError(identifier)
            vehicle = Vehicle(id=identifier, location=position, updated_at=observed,
                              available=True, capacity=registration["capacity"])
            transaction.set(active, vehicle.model_dump(mode="json"))
            transaction.delete(pending)

        write(self.db.transaction())

    def commit_order(self, order: Order, actor: str) -> None:
        """Reserve live stock and a vehicle and write the durable dispatch outbox."""
        warehouse = self.db.collection("warehouses").document(order.assignment.warehouse.id)
        vehicle = self.db.collection("fleet").document(order.assignment.vehicle.id)
        target = self.db.collection("relief_orders").document(order.id)
        outbox = self.db.collection("dispatch_outbox").document(order.id)

        @self.firestore.transactional
        def write(transaction: Any) -> None:
            if target.get(transaction=transaction).exists:
                return
            depot_record = warehouse.get(transaction=transaction).to_dict()
            vehicle_record = vehicle.get(transaction=transaction).to_dict()
            if not depot_record or not vehicle_record:
                raise ValueError("Verified warehouse or vehicle record missing.")
            actual = Vehicle.model_validate(vehicle_record)
            planned = order.assignment.vehicle
            if (not actual.available or actual.capacity < sum(order.assignment.items.values())
                    or not gps_is_fresh(actual.updated_at, time())
                    or distance(actual.location, planned.location) > VEHICLE_DRIFT_M):
                raise ValueError("Vehicle changed. Replan before approval.")
            if Warehouse.model_validate(depot_record).location != order.assignment.warehouse.location:
                raise ValueError("Warehouse location changed. Replan before approval.")
            stock = reserve_stock(depot_record["stock"], order.assignment.items)
            transaction.update(warehouse, {"stock": stock})
            transaction.update(vehicle, {"available": False})
            transaction.set(target, {"order": order.model_dump(mode="json"), "approved_by": actor})
            transaction.set(outbox, {"order_id": order.id, "published": False})

        write(self.db.transaction())

    def save_review(self, order: Order) -> None:
        """Persist an existing order's updated review state."""
        self.db.collection("relief_orders").document(order.id).update({"order": order.model_dump(mode="json")})

    def confirm_delivery(self, order: Order) -> None:
        """Persist a verified live handoff and release the vehicle."""
        target = self.db.collection("relief_orders").document(order.id)
        vehicle = self.db.collection("fleet").document(order.assignment.vehicle.id)

        @self.firestore.transactional
        def write(transaction: Any) -> None:
            stored = target.get(transaction=transaction).to_dict()
            if not stored:
                raise ValueError("No committed live order was found.")
            status = stored["order"]["status"]
            if status == "delivered":
                return
            if status != "dispatched":
                raise ValueError("The order needs review before a handoff can be confirmed.")
            transaction.update(target, {"order.status": "delivered", "order.progress": 1,
                                        "handoff_confirmed_at": int(time())})
            transaction.update(vehicle, {"available": True})

        write(self.db.transaction())

    def publish_pending(self, publisher: Any, topic: str, limit: int = 20) -> int:
        """Publish pending order identifiers and count successful sends."""
        from google.cloud.firestore_v1.base_query import FieldFilter
        pending = self.db.collection("dispatch_outbox").where(filter=FieldFilter("published", "==", False))
        count = 0
        for row in pending.limit(limit).stream(timeout=8):
            order_id = row.to_dict()["order_id"]
            publisher.publish(topic, order_id.encode(), order_id=order_id).result(timeout=8)
            row.reference.update({"published": True})
            count += 1
        return count
