import os
from typing import Protocol


class Events(Protocol):
    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        ...


class MockEvents:
    def __init__(self, store):
        self.store = store
        self.published = set()

    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        with self.store.lock:
            pending = self.store.orders.keys() - self.published
            self.published.update(pending)
            return len(pending)


class RealEvents:
    def __init__(self, store):
        self.store = store

    def flush(self) -> int:
        """Flush queued dispatch events and return the number sent."""
        from google.cloud import pubsub_v1
        with pubsub_v1.PublisherClient() as publisher:
            return self.store.publish_pending(publisher, os.environ["PUBSUB_TOPIC"])
