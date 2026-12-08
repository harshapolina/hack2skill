"""Provider selection: Google services in live mode, public services in keyless mode, seeded data in the demo."""

from pathlib import Path

from core.models import Assignment, Point, Route, Vehicle, Warehouse, WeatherReading

from .demo_live import HyderabadGeocoder, HyderabadRoutes, HyderabadWeather, offline, shared_public_data
from .events import Events, MockEvents, RealEvents
from .geocoding import Geocoder, RealGeocoder
from .local_store import LocalStore
from .maps import GoogleMaps
from .public_data import PublicData
from .routes import RealRoutes, Routes
from .store import MockStore, RealStore, Store
from .weather import RealWeather, Weather


class Providers:
    """The data sources one mission uses: store, events, weather, routes and geocoder."""

    operations: Store
    events: Events
    weather_client: Weather
    route_client: Routes
    geocoder: Geocoder

    def __init__(self, mock: bool, project: str = "", maps_key: str | None = None) -> None:
        self.operations = MockStore() if mock else RealStore(project)
        if isinstance(self.operations, MockStore):
            self.events = MockEvents(self.operations)
        else:
            self.events = RealEvents(self.operations)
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

    def weather(self, points: list[Point]) -> list[WeatherReading]:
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
    """Keyless live mode: SQLite records plus free public weather, routing and address services."""

    def __init__(self, path: str | Path, data: PublicData | None = None) -> None:
        # Deliberately skips Providers.__init__: no Google clients are created in keyless mode.
        self.operations = LocalStore(path)
        self.events = LocalEvents()
        self.geocoder = self.route_client = self.weather_client = data or PublicData()


class LocalEvents:
    """No-op event outbox: in keyless mode the SQLite order row is the durable handoff record."""

    def flush(self) -> int:
        """Return zero because local SQLite dispatch has no external outbox."""
        # In keyless mode the transactional SQLite order is the durable handoff record.
        return 0
