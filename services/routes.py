"""Road routing providers."""

from typing import Protocol

from core.models import Assignment, Route

from .maps import GoogleMaps


class Routes(Protocol):
    """Anything that returns road route candidates for an assignment."""

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return provider route candidates for the supplied assignment."""
        ...


class RealRoutes:
    """Google Routes API alternatives for each leg."""

    def __init__(self, maps: GoogleMaps) -> None:
        self.maps = maps

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return provider route candidates for the supplied assignment."""
        return self.maps.routes(assignment)

