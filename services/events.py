"""Dispatch events: approved orders are published from a durable outbox, so a crash never loses or duplicates one."""

import os
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .cloud import FirestoreOperations
    from .store import MockStore


class Events(Protocol):
    """Anything that can publish approved orders to downstream systems."""

    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        ...


class MockEvents:
    """Record which demo orders would have been published."""

    def __init__(self, store: "MockStore") -> None:
        self.store = store
        self.published: set[str] = set()

    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        with self.store.lock:
            pending = self.store.orders.keys() - self.published
            self.published.update(pending)
            return len(pending)


class RealEvents:
    """Publish approved orders from the Firestore outbox to Pub/Sub."""

    def __init__(self, store: "FirestoreOperations") -> None:
        self.store = store

    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        from google.cloud import pubsub_v1

        with pubsub_v1.PublisherClient() as publisher:
            return self.store.publish_pending(publisher, os.environ["PUBSUB_TOPIC"])
