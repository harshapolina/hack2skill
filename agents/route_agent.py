"""Route agent: the fastest road route that avoids every recorded hazard."""

from core.hazards import select_route
from core.models import Assignment, Hazard, Route
from services.providers import Providers


def evaluate(provider: Providers, assignment: Assignment, hazards: list[Hazard]) -> Route | None:
    """Choose the fastest route that passes recorded hazard checks."""
    return select_route(provider.routes(assignment), hazards, assignment.request.location)
