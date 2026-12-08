"""Fleet agent: which vehicles are free and, in live mode, have a GPS fix from the last 15 minutes."""

from time import time

from core.limits import gps_is_fresh
from core.models import Vehicle
from services.providers import Providers


def available_vehicles(provider: Providers, live: bool) -> list[Vehicle]:
    """Find available vehicles with a current position in live mode."""
    now = int(time())
    return [
        vehicle
        for vehicle in provider.fleet()
        if vehicle.available and (not live or gps_is_fresh(vehicle.updated_at, now))
    ]
