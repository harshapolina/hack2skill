"""Deterministic matching: which vehicle carries what from which depot, and why it won."""

from dataclasses import dataclass

from .hazards import distance
from .models import Assignment, AssignmentReason, Candidate, ReliefRequest, Vehicle, Warehouse
from .quantities import supply_quantities

CANDIDATES_SHOWN = 5
Stock = dict[str, dict[str, int]]
"""Remaining units per depot ID, per catalog item."""


@dataclass(frozen=True)
class Score:
    """One vehicle and depot pairing: how much it can carry and how far it travels."""

    vehicle: Vehicle
    warehouse: Warehouse
    load: int
    to_depot: float
    to_shelter: float
    completes: bool

    @property
    def trip(self) -> float:
        """Total metres: vehicle to depot, then depot to shelter."""
        return self.to_depot + self.to_shelter

    def rank(self) -> tuple[bool, float, float, str, str]:
        """Prefer the shortest trip that completes the request, else the largest partial load."""
        return (
            not self.completes,
            self.trip if self.completes else -self.load,
            self.trip,
            self.vehicle.id,
            self.warehouse.id,
        )

    def candidate(self, chosen: bool) -> Candidate:
        """Describe this pairing for the Assignments page."""
        return Candidate(
            vehicle=self.vehicle.id,
            capacity=self.vehicle.capacity,
            depot=self.warehouse.name,
            to_depot_m=round(self.to_depot),
            to_shelter_m=round(self.to_shelter),
            trip_m=round(self.trip),
            load=self.load,
            completes=self.completes,
            chosen=chosen,
        )


def _score(
    vehicle: Vehicle, warehouse: Warehouse, request: ReliefRequest, needed: dict[str, int], stock: dict[str, int]
) -> Score:
    """Measure one vehicle and depot pairing against what the request still needs."""
    load = min(vehicle.capacity, sum(min(count, stock.get(item, 0)) for item, count in needed.items()))
    return Score(
        vehicle,
        warehouse,
        load,
        distance(vehicle.location, warehouse.location),
        distance(warehouse.location, request.location),
        load >= sum(needed.values()),
    )


def _reason(chosen: Score, outstanding: int) -> str:
    """Explain in plain words why this pairing won."""
    vehicle, warehouse = chosen.vehicle, chosen.warehouse
    if chosen.completes:
        return (
            f"{vehicle.id} ({vehicle.capacity} units) is {chosen.to_depot / 1000:.1f} km from {warehouse.name}; "
            f"that pairing is the shortest total trip ({chosen.trip / 1000:.1f} km) that carries all "
            f"{outstanding} units in one run."
        )
    return (
        f"No single vehicle can carry all {outstanding} units, so the largest load ({chosen.load} units on "
        f"{vehicle.id} from {warehouse.name}) goes first and the rest is split onto another vehicle."
    )


def _ranked(
    request: ReliefRequest, needed: dict[str, int], warehouses: list[Warehouse], fleet: dict[str, Vehicle], stock: Stock
) -> list[Score]:
    """Score every free vehicle against every depot, best first, dropping pairings that carry nothing."""
    scores = (
        _score(vehicle, warehouse, request, needed, stock[warehouse.id])
        for vehicle in fleet.values()
        if vehicle.capacity
        for warehouse in warehouses
    )
    return sorted((score for score in scores if score.load > 0), key=Score.rank)


def _load(needed: dict[str, int], capacity: int, depot_stock: dict[str, int]) -> dict[str, int]:
    """Fill one vehicle from one depot, deducting from what is still needed and from the depot."""
    items = {}
    for item, count in needed.items():
        take = min(count, capacity, depot_stock.get(item, 0))
        if take:
            items[item] = take
            needed[item] -= take
            capacity -= take
            depot_stock[item] -= take
    return items


def _plan_request(
    request: ReliefRequest, warehouses: list[Warehouse], fleet: dict[str, Vehicle], stock: Stock
) -> list[Assignment] | None:
    """Assign vehicles until the request is covered; None if it cannot be, leaving fleet and stock to roll back."""
    needed = (request.quantities or supply_quantities(request.people, request.items)).copy()
    assignments = []
    while any(needed.values()):
        outstanding = sum(needed.values())
        scores = _ranked(request, needed, warehouses, fleet, stock)
        if not scores:
            return None
        chosen = scores[0]
        items = _load(needed, chosen.vehicle.capacity, stock[chosen.warehouse.id])
        fleet.pop(chosen.vehicle.id)
        why = AssignmentReason(
            reason=_reason(chosen, outstanding),
            considered=len(scores),
            candidates=[score.candidate(score is chosen) for score in scores[:CANDIDATES_SHOWN]],
        )
        assignments.append(
            Assignment(request=request, vehicle=chosen.vehicle, warehouse=chosen.warehouse, items=items, why=why)
        )
    return assignments


def match(
    requests: list[ReliefRequest], warehouses: list[Warehouse], vehicles: list[Vehicle]
) -> tuple[list[Assignment], list[str]]:
    """Assign vehicles and depot stock to requests, recording why each pairing won.

    Each request is planned against a copy of the remaining stock and fleet, so a request that cannot be fully
    covered is reported as unmatched without consuming anything.
    """
    stock: Stock = {warehouse.id: warehouse.stock.copy() for warehouse in warehouses}
    fleet = {vehicle.id: vehicle for vehicle in vehicles if vehicle.available}
    assignments: list[Assignment] = []
    unmatched: list[str] = []
    for request in requests:
        trial_stock = {key: items.copy() for key, items in stock.items()}
        trial_fleet = fleet.copy()
        planned = _plan_request(request, warehouses, trial_fleet, trial_stock)
        if planned is None:
            unmatched.append(request.id)
            continue
        stock, fleet = trial_stock, trial_fleet
        assignments.extend(planned)
    return assignments, unmatched


def reserve_stock(stock: dict[str, int], items: dict[str, int]) -> dict[str, int]:
    """Return the stock left after taking the items, or raise if any item is short."""
    if any(stock.get(item, 0) < count for item, count in items.items()):
        raise ValueError("Stock changed. Replan before submitting.")
    return {item: count - items.get(item, 0) for item, count in stock.items()}
