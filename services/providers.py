from core.models import Assignment, Point, Route, Vehicle, Warehouse

from .demo_live import HyderabadGeocoder, HyderabadRoutes, HyderabadWeather, offline, shared_public_data
from .events import MockEvents, RealEvents
from .geocoding import RealGeocoder
from .local_store import LocalStore
from .maps import GoogleMaps
from .public_data import PublicData
from .routes import RealRoutes
from .store import MockStore, RealStore
from .weather import RealWeather


class Providers:
    def __init__(self, mock, project="", maps_key=None):
        self.operations = MockStore() if mock else RealStore(project)
        self.events = MockEvents(self.operations) if mock else RealEvents(self.operations)
        if mock:
            # Seeded Hyderabad stock and fleet, but real weather, roads and addresses when online.
            public = None if offline() else shared_public_data()
            self.weather_client = HyderabadWeather(public)
            self.route_client = HyderabadRoutes(public)
            self.geocoder = HyderabadGeocoder(public)
            return
        maps = GoogleMaps(key=maps_key)
        self.weather_client = RealWeather(maps)
        self.route_client = RealRoutes(maps)
        self.geocoder = RealGeocoder(maps)

    def weather(self, points: list[Point]) -> list[dict]:
        """Read the selected provider's weather observations."""
        return self.weather_client.weather(points)

    def fleet(self) -> list[Vehicle]:
        """Read the selected store's fleet records."""
        return self.operations.fleet()

    def inventory(self) -> list[Warehouse]:
        """Read the selected store's warehouse records."""
        return self.operations.inventory()

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return road alternatives from the selected provider."""
        return self.route_client.routes(assignment)


class PublicProviders(Providers):
    def __init__(self, path, data=None):
        self.operations = LocalStore(path)
        self.events = LocalEvents()
        self.geocoder = self.route_client = self.weather_client = data or PublicData()


class LocalEvents:
    def flush(self) -> int:
        """Return zero because local SQLite dispatch has no external outbox."""
        # In keyless mode the transactional SQLite order is the durable handoff record.
        return 0
