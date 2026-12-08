from .hazards import distance
from .models import Assignment, AssignmentReason, Candidate, ReliefRequest, Vehicle, Warehouse
from .quantities import supply_quantities

CANDIDATES_SHOWN = 5


def _score(vehicle: Vehicle, warehouse: Warehouse, request: ReliefRequest, needed: dict[str, int],
           stock: dict[str, int], outstanding: int) -> dict:
    """Measure one vehicle and depot pairing: how much it can carry and how far it travels."""
    load = min(vehicle.capacity, sum(min(count, stock.get(item, 0)) for item, count in needed.items()))
    to_depot = distance(vehicle.location, warehouse.location)
    to_shelter = distance(warehouse.location, request.location)
    return {"vehicle": vehicle, "warehouse": warehouse, "load": load, "to_depot": to_depot,
            "to_shelter": to_shelter, "trip": to_depot + to_shelter, "completes": load >= outstanding}


def _rank(score: dict) -> tuple:
    """Prefer the shortest trip that completes the request, else the largest partial load."""
    complete = score["completes"]
    return (not complete, score["trip"] if complete else -score["load"], score["trip"],
            score["vehicle"].id, score["warehouse"].id)


def _reason(chosen: dict, outstanding: int) -> str:
    vehicle, warehouse = chosen["vehicle"], chosen["warehouse"]
    if chosen["completes"]:
        return (f"{vehicle.id} ({vehicle.capacity} units) is {chosen['to_depot'] / 1000:.1f} km from {warehouse.name}; "
                f"that pairing is the shortest total trip ({chosen['trip'] / 1000:.1f} km) that carries all "
                f"{outstanding} units in one run.")
    return (f"No single vehicle can carry all {outstanding} units, so the largest load ({chosen['load']} units on "
            f"{vehicle.id} from {warehouse.name}) goes first and the rest is split onto another vehicle.")


def match(requests: list[ReliefRequest], warehouses: list[Warehouse], vehicles: list[Vehicle]):
    """Assign vehicles and depot stock to requests, recording why each pairing won."""
    remaining = {warehouse.id: warehouse.stock.copy() for warehouse in warehouses}
    available = {vehicle.id: vehicle for vehicle in vehicles if vehicle.available}
    assignments, unmatched = [], []
    for request in requests:
        needed = (request.quantities or supply_quantities(request.people, request.items)).copy()
        trial_stock = {key: stock.copy() for key, stock in remaining.items()}
        trial_fleet = available.copy()
        trial = []
        while any(needed.values()):
            outstanding = sum(needed.values())
            scores = sorted((_score(vehicle, warehouse, request, needed, trial_stock[warehouse.id], outstanding)
                             for vehicle in trial_fleet.values() for warehouse in warehouses if vehicle.capacity),
                            key=_rank)
            scores = [score for score in scores if score["load"] > 0]
            if not scores:
                break
            chosen = scores[0]
            vehicle, warehouse = chosen["vehicle"], chosen["warehouse"]
            capacity = vehicle.capacity
            items = {}
            for item, count in needed.items():
                take = min(count, capacity, trial_stock[warehouse.id].get(item, 0))
                if take:
                    items[item] = take
                    needed[item] -= take
                    capacity -= take
                    trial_stock[warehouse.id][item] -= take
            trial_fleet.pop(vehicle.id)
            why = AssignmentReason(reason=_reason(chosen, outstanding), considered=len(scores), candidates=[
                Candidate(vehicle=score["vehicle"].id, capacity=score["vehicle"].capacity, depot=score["warehouse"].name,
                          to_depot_m=round(score["to_depot"]), to_shelter_m=round(score["to_shelter"]),
                          trip_m=round(score["trip"]), load=score["load"], completes=score["completes"],
                          chosen=score is chosen)
                for score in scores[:CANDIDATES_SHOWN]])
            trial.append(Assignment(request=request, vehicle=vehicle, warehouse=warehouse, items=items, why=why))
        if any(needed.values()):
            unmatched.append(request.id)
            continue
        remaining, available = trial_stock, trial_fleet
        assignments.extend(trial)
    return assignments, unmatched


def reserve_stock(stock, items):
    if any(stock.get(item, 0) < count for item, count in items.items()):
        raise ValueError("Stock changed. Replan before submitting.")
    return {item: count - items.get(item, 0) for item, count in stock.items()}
