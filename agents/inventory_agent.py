"""Inventory agent: which depots near the shelter hold the requested supplies."""

from core.models import ReliefRequest, Warehouse
from core.region import nearby_depots
from services.providers import Providers


def available_stock(provider: Providers, requests: list[ReliefRequest] | None = None) -> list[Warehouse]:
    """Read stocked warehouses, limited to depots near the requests when requests are given."""
    stocked = [warehouse for warehouse in provider.inventory() if any(warehouse.stock.values())]
    if not requests:
        return stocked
    selected: dict[str, Warehouse] = {}
    for request in requests:
        for depot, _ in nearby_depots(stocked, request.location):
            selected.setdefault(depot.id, depot)
    return list(selected.values())


def describe_nearby(depots: list[Warehouse], requests: list[ReliefRequest], limit: int = 3) -> str:
    """Summarise the nearest depots to the first request for the activity log."""
    if not depots or not requests:
        return f"Checked stock across {len(depots)} warehouses."
    ranked = nearby_depots(depots, requests[0].location)[:limit]
    listed = ", ".join(f"{depot.name} {meters / 1000:.1f} km" for depot, meters in ranked)
    return f"Nearest stocked depots: {listed}."
