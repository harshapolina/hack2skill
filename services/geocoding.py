"""Address lookup with a bounded LRU cache, so repeated shelter addresses cost one API call."""

from functools import lru_cache
from typing import Protocol

from core.models import Place

from .maps import GoogleMaps

GEOCODE_CACHE_SIZE = 128


@lru_cache(maxsize=GEOCODE_CACHE_SIZE)
def cached_geocode(maps: GoogleMaps, address: str) -> Place:
    """Resolve and cache submitted addresses by provider instance."""
    return maps.geocode(address)


class Geocoder(Protocol):
    """Anything that turns an address into a point."""

    def geocode(self, address: str) -> Place:
        """Resolve a submitted address with the selected geocoder."""
        ...


class RealGeocoder:
    """Google Geocoding with a bounded cache."""

    def __init__(self, maps: GoogleMaps) -> None:
        self.maps = maps

    def geocode(self, address: str) -> Place:
        """Resolve a submitted address with the selected geocoder."""
        return cached_geocode(self.maps, " ".join(address.split()))
