from typing import Protocol

from core.models import Assignment, Route


class Routes(Protocol):
    def routes(self, assignment: Assignment) -> list[Route]:
        """Return provider route candidates for the supplied assignment."""
        ...


class RealRoutes:
    def __init__(self, maps):
        self.maps = maps

    def routes(self, assignment: Assignment) -> list[Route]:
        """Return provider route candidates for the supplied assignment."""
        return self.maps.routes(assignment)

