"""One contract suite, run against every persistent store: SQLite (keyless live) and Firestore (Google live).

Firestore runs against an in-memory fake that follows the google-cloud-firestore calls the store makes, so the suite
needs no credentials or network.
"""

import sys
from time import time
from types import ModuleType

import pytest

from core.models import Assignment, Hazard, Order, Point, ReliefRequest, Warehouse

DEPOT = Point(lat=17.40, lon=78.50)
SHELTER = Point(lat=17.42, lon=78.52)


class AlreadyExists(Exception):
    """Stand-in for google.api_core.exceptions.AlreadyExists."""


class Snapshot:
    def __init__(self, reference, data):
        self.reference, self._data = reference, data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class Document:
    def __init__(self, rows, key):
        self.rows, self.key = rows, key

    def get(self, timeout=None, transaction=None):
        return Snapshot(self, self.rows.get(self.key))

    def set(self, data, timeout=None):
        self.rows[self.key] = dict(data)

    def create(self, data, timeout=None):
        if self.key in self.rows:
            raise AlreadyExists(self.key)
        self.set(data)

    def update(self, fields, timeout=None):
        row = self.rows[self.key]
        for path, value in fields.items():
            *parents, leaf = path.split(".")
            target = row
            for part in parents:
                target = target[part]
            target[leaf] = value

    def delete(self):
        self.rows.pop(self.key, None)


class Query:
    def __init__(self, rows, field=None, value=None, size=None):
        self.rows, self.field, self.value, self.size = rows, field, value, size

    def where(self, filter):  # noqa: A002 - mirrors the google-cloud-firestore keyword
        return Query(self.rows, filter.field, filter.value)

    def limit(self, size):
        return Query(self.rows, self.field, self.value, size)

    def stream(self, timeout=None):
        keys = [key for key, row in self.rows.items() if self.field is None or row.get(self.field) == self.value]
        return [Snapshot(Document(self.rows, key), self.rows[key]) for key in keys[: self.size]]


class Collection(Query):
    def document(self, key):
        return Document(self.rows, key)


class Transaction:
    def update(self, reference, fields):
        reference.update(fields)

    def set(self, reference, data):
        reference.set(data)

    def delete(self, reference):
        reference.delete()


class FakeClient:
    def __init__(self, project=None):
        self.data = {}

    def collection(self, name):
        return Collection(self.data.setdefault(name, {}))

    def transaction(self):
        return Transaction()


class FieldFilter:
    def __init__(self, field, op, value):
        self.field, self.op, self.value = field, op, value


@pytest.fixture
def fake_firestore(monkeypatch):
    """Install minimal google.cloud.firestore and google.api_core modules."""
    firestore = ModuleType("google.cloud.firestore")
    firestore.Client = FakeClient
    firestore.transactional = lambda function: function
    exceptions = ModuleType("google.api_core.exceptions")
    exceptions.AlreadyExists = AlreadyExists
    base_query = ModuleType("google.cloud.firestore_v1.base_query")
    base_query.FieldFilter = FieldFilter
    cloud = ModuleType("google.cloud")
    cloud.firestore = firestore
    modules = {
        "google": ModuleType("google"),
        "google.cloud": cloud,
        "google.cloud.firestore": firestore,
        "google.api_core": ModuleType("google.api_core"),
        "google.api_core.exceptions": exceptions,
        "google.cloud.firestore_v1": ModuleType("google.cloud.firestore_v1"),
        "google.cloud.firestore_v1.base_query": base_query,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)


@pytest.fixture(params=["sqlite", "firestore"])
def store(request, tmp_path):
    if request.param == "sqlite":
        from services.local_store import LocalStore

        return LocalStore(tmp_path / "records.sqlite3")
    request.getfixturevalue("fake_firestore")
    from services.cloud import FirestoreOperations

    return FirestoreOperations("test-project")


def stocked(store, water=100):
    warehouse = Warehouse(id="W1", name="Uppal depot", location=DEPOT, stock={"Water": water})
    store.create_warehouse(warehouse)
    store.register_vehicle("V1", 50)
    store.record_position("V1", DEPOT, int(time()))
    return warehouse, next(row for row in store.fleet() if row.id == "V1")


def order(warehouse, vehicle, water=30, key="O1"):
    request = ReliefRequest(id="R1", name="Shelter", location=SHELTER, people=10, items=["Water"], priority="HIGH")
    assignment = Assignment(request=request, vehicle=vehicle, warehouse=warehouse, items={"Water": water})
    return Order(id=key, assignment=assignment, route=None, status="dispatched")


def test_warehouses_are_created_once(store):
    stocked(store)
    assert [row.id for row in store.inventory()] == ["W1"]
    with pytest.raises(ValueError):
        store.create_warehouse(Warehouse(id="W1", name="Copy", location=DEPOT, stock={}))


def test_vehicles_join_the_fleet_only_after_their_first_gps_fix(store):
    store.register_vehicle("V1", 40)
    store.require_vehicle("V1")
    assert store.fleet() == []
    with pytest.raises(ValueError):
        store.register_vehicle("V1", 40)
    with pytest.raises(KeyError):
        store.require_vehicle("missing")
    with pytest.raises(KeyError):
        store.record_position("missing", DEPOT, 10)
    store.record_position("V1", DEPOT, 100)
    assert store.fleet()[0].available and store.fleet()[0].capacity == 40
    with pytest.raises(ValueError):
        store.register_vehicle("V1", 40)


def test_older_gps_readings_are_ignored(store):
    store.register_vehicle("V1", 40)
    store.record_position("V1", DEPOT, 100)
    with pytest.raises(ValueError):
        store.record_position("V1", SHELTER, 100)
    store.record_position("V1", SHELTER, 200)
    assert store.fleet()[0].location == SHELTER


def test_committing_an_order_reserves_stock_and_the_vehicle_once(store):
    warehouse, vehicle = stocked(store)
    approved = order(warehouse, vehicle)
    store.commit_order(approved, "operator@example.org")
    store.commit_order(approved, "operator@example.org")  # a retry must not deduct twice
    assert store.inventory()[0].stock == {"Water": 70}
    assert store.fleet()[0].available is False


def test_orders_are_refused_when_stock_or_records_changed(store):
    warehouse, vehicle = stocked(store, water=10)
    with pytest.raises(ValueError):
        store.commit_order(order(warehouse, vehicle, water=30), "operator")
    moved = warehouse.model_copy(update={"location": SHELTER})
    with pytest.raises(ValueError):
        store.commit_order(order(moved, vehicle, water=5), "operator")
    ghost = vehicle.model_copy(update={"id": "GHOST"})
    with pytest.raises(ValueError):
        store.commit_order(order(warehouse, ghost, water=5), "operator")
    stale = vehicle.model_copy(update={"location": SHELTER})
    with pytest.raises(ValueError):
        store.commit_order(order(warehouse, stale, water=5), "operator")
    assert store.inventory()[0].stock == {"Water": 10}


def test_handoff_releases_the_vehicle_and_is_idempotent(store):
    warehouse, vehicle = stocked(store)
    approved = order(warehouse, vehicle)
    with pytest.raises(ValueError):
        store.confirm_delivery(approved)
    store.commit_order(approved, "operator")
    store.confirm_delivery(approved)
    store.confirm_delivery(approved)
    assert store.fleet()[0].available is True


def test_orders_under_review_cannot_be_handed_off(store):
    warehouse, vehicle = stocked(store)
    approved = order(warehouse, vehicle)
    store.commit_order(approved, "operator")
    store.save_review(approved.model_copy(update={"status": "review_required"}))
    with pytest.raises(ValueError):
        store.confirm_delivery(approved)


def test_hazards_are_shared(store):
    hazard = Hazard(id="flood/bridge", center=SHELTER, radius_m=300)
    store.save_hazard(hazard)
    store.save_hazard(hazard)
    assert [row.id for row in store.list_hazards()] == ["flood/bridge"]


class Publisher:
    def __init__(self):
        self.sent = []

    def publish(self, topic, data, order_id):
        self.sent.append((topic, data, order_id))
        return type("Future", (), {"result": lambda self, timeout=None: "message-id"})()


def test_firestore_outbox_publishes_each_approved_order_once(fake_firestore):
    from services.cloud import FirestoreOperations

    store = FirestoreOperations("test-project")
    warehouse, vehicle = stocked(store)
    store.commit_order(order(warehouse, vehicle), "operator")
    publisher = Publisher()
    assert store.publish_pending(publisher, "projects/p/topics/dispatch") == 1
    assert store.publish_pending(publisher, "projects/p/topics/dispatch") == 0
    assert publisher.sent == [("projects/p/topics/dispatch", b"O1", "O1")]
