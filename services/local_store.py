"""Persistent keyless live records and transactional dispatch."""
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import time
from typing import Iterator

from core.hazards import distance
from core.limits import VEHICLE_DRIFT_M, gps_is_fresh
from core.matching import reserve_stock
from core.models import Hazard, Order, Point, Vehicle, Warehouse


class LocalStore:
    """SQLite fleet, stock, hazards and orders for keyless live mode, one transaction per dispatch."""

    def __init__(self, path: str | Path) -> None:
        self.path = path
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS warehouses (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS fleet (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS registrations (id TEXT PRIMARY KEY, capacity INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS hazards (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        """Open a SQLite connection with a write transaction when requested."""
        with closing(sqlite3.connect(self.path, timeout=8)) as db, db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def inventory(self) -> list[Warehouse]:
        """Load locally confirmed warehouse records."""
        with self.connection() as db:
            return [Warehouse.model_validate_json(row[0]) for row in db.execute("SELECT payload FROM warehouses")]

    def list_hazards(self) -> list[Hazard]:
        """Read hazards persisted by keyless live operations."""
        with self.connection() as db:
            return [Hazard.model_validate_json(row[0]) for row in db.execute("SELECT payload FROM hazards")]

    def save_hazard(self, hazard: Hazard) -> None:
        """Persist or refresh one shared hazard."""
        with self.connection(write=True) as db:
            db.execute("INSERT INTO hazards VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (hazard.id, hazard.model_dump_json()))

    def fleet(self) -> list[Vehicle]:
        """Load local vehicle records."""
        with self.connection() as db:
            return [Vehicle.model_validate_json(row[0]) for row in db.execute("SELECT payload FROM fleet")]

    def create_warehouse(self, warehouse: Warehouse) -> None:
        """Create a local warehouse without replacing existing stock."""
        with self.connection(write=True) as db:
            try:
                db.execute("INSERT INTO warehouses VALUES (?, ?)", (warehouse.id, warehouse.model_dump_json()))
            except sqlite3.IntegrityError:
                raise ValueError("This warehouse ID already exists.") from None

    def require_vehicle(self, identifier: str) -> None:
        """Require a registered vehicle before issuing its GPS link."""
        with self.connection() as db:
            if not db.execute("SELECT id FROM registrations WHERE id=? UNION SELECT id FROM fleet WHERE id=?",
                              (identifier, identifier)).fetchone():
                raise KeyError(identifier)

    def register_vehicle(self, identifier: str, capacity: int) -> None:
        """Create a local vehicle registration awaiting GPS."""
        with self.connection(write=True) as db:
            if db.execute("SELECT id FROM fleet WHERE id=? UNION SELECT id FROM registrations WHERE id=?",
                          (identifier, identifier)).fetchone():
                raise ValueError("This vehicle ID already exists.")
            db.execute("INSERT INTO registrations VALUES (?, ?)", (identifier, capacity))

    def record_position(self, identifier: str, position: Point, observed: int) -> None:
        """Record a newer GPS point while preserving vehicle availability."""
        with self.connection(write=True) as db:
            existing = db.execute("SELECT payload FROM fleet WHERE id=?", (identifier,)).fetchone()
            if existing:
                vehicle = Vehicle.model_validate_json(existing[0])
                if observed <= (vehicle.updated_at or 0):
                    raise ValueError("The fleet already has a newer GPS reading.")
                vehicle = vehicle.model_copy(update={"location": position, "updated_at": observed})
                db.execute("UPDATE fleet SET payload=? WHERE id=?", (vehicle.model_dump_json(), identifier))
                return
            registration = db.execute("SELECT capacity FROM registrations WHERE id=?", (identifier,)).fetchone()
            if not registration:
                raise KeyError(identifier)
            vehicle = Vehicle(id=identifier, location=position, updated_at=observed,
                              available=True, capacity=registration[0])
            db.execute("INSERT INTO fleet VALUES (?, ?)", (identifier, vehicle.model_dump_json()))
            db.execute("DELETE FROM registrations WHERE id=?", (identifier,))

    def commit_order(self, order: Order, actor: str) -> None:
        """Reserve stock and fleet capacity in one local transaction."""
        assignment = order.assignment
        with self.connection(write=True) as db:
            if db.execute("SELECT id FROM orders WHERE id=?", (order.id,)).fetchone():
                return
            raw_depot = db.execute("SELECT payload FROM warehouses WHERE id=?", (assignment.warehouse.id,)).fetchone()
            raw_vehicle = db.execute("SELECT payload FROM fleet WHERE id=?", (assignment.vehicle.id,)).fetchone()
            if not raw_depot or not raw_vehicle:
                raise ValueError("The assigned warehouse or vehicle is missing.")
            depot = Warehouse.model_validate_json(raw_depot[0])
            vehicle = Vehicle.model_validate_json(raw_vehicle[0])
            if (not vehicle.available or vehicle.capacity < sum(assignment.items.values())
                    or not gps_is_fresh(vehicle.updated_at, time())
                    or distance(vehicle.location, assignment.vehicle.location) > VEHICLE_DRIFT_M):
                raise ValueError("Vehicle location or availability changed. Replan before approval.")
            if depot.location != assignment.warehouse.location:
                raise ValueError("Warehouse location changed. Replan before approval.")
            updated = depot.model_copy(update={"stock": reserve_stock(depot.stock, assignment.items)})
            assigned = vehicle.model_copy(update={"available": False})
            db.execute("UPDATE warehouses SET payload=? WHERE id=?", (updated.model_dump_json(), depot.id))
            db.execute("UPDATE fleet SET payload=? WHERE id=?", (assigned.model_dump_json(), vehicle.id))
            db.execute("INSERT INTO orders VALUES (?, ?, ?)", (order.id, order.status, order.model_dump_json()))

    def save_review(self, order: Order) -> None:
        """Persist a new route review state for a dispatched order."""
        with self.connection(write=True) as db:
            db.execute("UPDATE orders SET status=?, payload=? WHERE id=? AND status='dispatched'",
                       (order.status, order.model_dump_json(), order.id))

    def confirm_delivery(self, order: Order) -> None:
        """Confirm a local handoff and release its vehicle transactionally."""
        with self.connection(write=True) as db:
            saved = db.execute("SELECT status FROM orders WHERE id=?", (order.id,)).fetchone()
            if saved == ("delivered",):
                return
            if saved != ("dispatched",):
                raise ValueError("This order needs review before confirming a handoff.")
            identifier = order.assignment.vehicle.id
            raw = db.execute("SELECT payload FROM fleet WHERE id=?", (identifier,)).fetchone()
            if not raw:
                raise ValueError("Assigned vehicle no longer exists.")
            vehicle = Vehicle.model_validate_json(raw[0]).model_copy(update={"available": True})
            delivered = order.model_copy(update={"status": "delivered", "progress": 1})
            db.execute("UPDATE orders SET status=?, payload=? WHERE id=?", (delivered.status, delivered.model_dump_json(), order.id))
            db.execute("UPDATE fleet SET payload=? WHERE id=?", (vehicle.model_dump_json(), identifier))
