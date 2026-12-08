from time import time

from core.models import Vehicle
from services.providers import Providers


def available_vehicles(provider: Providers, live: bool) -> list[Vehicle]:
    """Find available vehicles with a current position in live mode."""
    now = int(time())
    return [vehicle for vehicle in provider.fleet() if vehicle.available and
            (not live or vehicle.updated_at is not None and 0 <= now - vehicle.updated_at <= 900)]
