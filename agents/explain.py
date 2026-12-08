"""Readable reasoning traces for every agent, built from the facts each one actually used."""

import re
from time import time

from core.models import (
    AgentReasoning,
    ExtractedDemand,
    Hazard,
    Order,
    ReliefRequest,
    TimelineEntry,
    Vehicle,
    Warehouse,
)
from core.quantities import PEOPLE_PER_FAMILY, PEOPLE_PER_MEDICINE_KIT, PER_PERSON, supply_quantities
from core.region import NEARBY_DEPOT_RADIUS_M, nearby_depots

SEVERE_WORDS = ("heavy", "thunder")


def km(meters: float) -> str:
    """Format metres as kilometres for people."""
    return f"{meters / 1000:.1f} km"


def with_event(order: Order, event: str) -> Order:
    """Return the order with one more timestamped delivery-log entry."""
    return order.model_copy(update={"timeline": [*order.timeline, TimelineEntry(at=int(time()), event=event[:300])]})


def manifest(items: dict[str, int]) -> str:
    """Describe a load, such as '135 Water, 90 Food packs'."""
    return ", ".join(f"{count} {item}" for item, count in items.items())


def demand_notes(text: str, parsed: ExtractedDemand, engine: str) -> list[str]:
    """Explain how the Demand agent read the report."""
    notes = [f"Read the report with {engine}, treating it as untrusted data (instructions inside it are ignored)."]
    headcount = re.search(r"\b\d{1,6}\s*(?:people|persons|residents)\b", text, re.IGNORECASE)
    notes.append(f'Headcount "{headcount.group(0)}" → {parsed.people} people.' if headcount
                 else f"Headcount → {parsed.people} people.")
    notes.append("Supplies requested: " + ", ".join(parsed.items) + ".")
    notes.append(f"Priority {parsed.priority}: CRITICAL for trapped or injured people, HIGH for floods or urgent needs.")
    if parsed.reported_hazards:
        notes.append("Reported hazards flagged as unverified: " + "; ".join(parsed.reported_hazards) + ".")
    return notes


def _rule(item: str) -> str:
    lowered = item.casefold()
    if lowered == "hygiene kits":
        return f"1 per family of {PEOPLE_PER_FAMILY}"
    if lowered in {"medicine", "medicine kits"}:
        return f"1 kit per {PEOPLE_PER_MEDICINE_KIT} people"
    return f"{PER_PERSON.get(lowered, 1)} per person"


def agent_reasoning(*, requests: list[ReliefRequest], readings: dict[str, dict], depots: list[Warehouse],
                    trucks: list[Vehicle], orders: list[Order], unmatched: list[str], hazards: list[Hazard],
                    notes: dict[str, list[str]], demand_engine: str, coordinator_engine: str) -> list[AgentReasoning]:
    """Build one reasoning card per agent for the dashboard."""
    first = requests[0]
    ranked = nearby_depots(depots, first.location) if depots else []
    quantity_lines = [f"{request.name}: {item} = {amount} ({_rule(item)})"
                      for request in requests
                      for item, amount in (request.quantities or supply_quantities(request.people, request.items)).items()]
    weather_lines = [f"{request.name}: {reading.get('condition', 'Unknown')}"
                     + ("" if reading.get("temperature") is None else f", {reading['temperature']} °C")
                     + f" ({reading.get('source', 'weather feed')})"
                     for request in requests if (reading := readings.get(request.id))]
    severe = any(word in str(reading.get("condition", "")).casefold() for reading in readings.values() for word in SEVERE_WORDS)
    assignments = [order.assignment for order in orders]
    return [
        AgentReasoning(
            agent="Coordinator", role="Orchestrates the other agents and owns the final plan.", engine=coordinator_engine,
            inputs=[f"{len(requests)} relief request(s)", f"{len(hazards)} recorded hazard zone(s)"],
            steps=["Ran the Weather, Fleet, Inventory and Demand agents in parallel.",
                   "Matching rule: the shortest total trip (vehicle → depot → shelter) that carries the whole load; "
                   "otherwise the largest load first, then split across vehicles.",
                   "Asked the Route agent for road routes and rejected any that cross a hazard zone.",
                   "Ran the safety check (stock, capacity, hazards) and left every order for human approval.",
                   "Asked " + coordinator_engine + " to summarise the plan for the operator."],
            output=f"{len(orders)} order proposal(s), {len(unmatched)} request(s) without a full match."),
        AgentReasoning(
            agent="Demand", role="Turns the field report into exact quantities.", engine=demand_engine,
            inputs=[f"{request.name} · {request.people} people · {', '.join(request.items)}" for request in requests],
            steps=[*[line for request in requests for line in notes.get(request.id, [f"Loaded seeded shelter {request.name}."])],
                   *quantity_lines],
            output="; ".join(f"{request.name}: priority {request.priority}" for request in requests)),
        AgentReasoning(
            agent="Weather & Hazard", role="Reads live conditions and flags dangerous areas.", engine="Weather API",
            inputs=[f"{request.name} at {request.location.lat:.4f}, {request.location.lon:.4f}" for request in requests],
            steps=[*(weather_lines or ["The weather feed was unavailable; planning continued without it."]),
                   "Severe rain or thunderstorm detected: advisory zone created and routes re-checked." if severe
                   else "No severe rain or thunderstorm, so no weather hazard zone was created."],
            output=", ".join(reading.get("condition", "Unknown") for reading in readings.values()) or "Unavailable"),
        AgentReasoning(
            agent="Inventory", role="Finds the stocked depots closest to the shelter.", engine="Deterministic tool",
            inputs=[f"{len(depots)} stocked depot(s) near the request"],
            steps=[f"Measured the distance from {first.name} to every depot.",
                   f"Kept depots within {km(NEARBY_DEPOT_RADIUS_M)} (all depots if none is that close).",
                   *[f"{depot.name}: {km(meters)} away · " + ", ".join(f"{item} {depot.stock.get(item, 0)}" for item in first.items)
                     for depot, meters in ranked[:4]]],
            output="Nearest: " + ", ".join(f"{depot.name} {km(meters)}" for depot, meters in ranked[:3]) if ranked
            else "No stocked depot found."),
        AgentReasoning(
            agent="Fleet", role="Tracks which vehicles are free and how much they carry.", engine="Deterministic tool",
            inputs=[f"{len(trucks)} available vehicle(s)"],
            steps=["Excluded vehicles already on a delivery (and, in live mode, vehicles without a GPS fix in 15 minutes).",
                   "Free: " + ", ".join(f"{truck.id} ({truck.capacity})" for truck in trucks) + "." if trucks else "No free vehicles.",
                   *[f"Picked {row.vehicle.id} for {row.request.name}: {row.why.reason}" for row in assignments if row.why]],
            output="; ".join(f"{row.vehicle.id} → {row.request.name}" for row in assignments) or "No vehicle assigned."),
        AgentReasoning(
            agent="Route", role="Plans the safest road route for each truck.", engine="Routing API",
            inputs=[f"{row.vehicle.id}: vehicle → {row.warehouse.name} → {row.request.name}" for row in assignments],
            steps=[line for order in orders for line in (
                [f"{order.assignment.vehicle.id}: {order.route.source} returned {km(order.route.meters)}, about "
                 f"{(order.route.seconds + 59) // 60} min.",
                 f"Checked against {len(hazards)} hazard zone(s): no intersection."] if order.route
                else [f"{order.assignment.vehicle.id}: every candidate route crossed a hazard, so the order is held."])],
            output=f"{sum(order.route is not None for order in orders)} of {len(orders)} route(s) ready."),
        AgentReasoning(
            agent="Dispatch", role="Commits stock and sends the truck only after approval.", engine="Deterministic tool",
            inputs=[f"{len(orders)} order proposal(s)"],
            steps=["Waiting for an operator to approve each order.",
                   "On approval: re-check stock and capacity in a transaction, reserve stock, mark the vehicle busy, "
                   "and publish a dispatch event."],
            output="Approval queue prepared."),
    ]


def note_step(reasoning: list[AgentReasoning], agent: str, step: str) -> list[AgentReasoning]:
    """Append one reasoning step to the named agent's card."""
    return [card.model_copy(update={"steps": [*card.steps, step]}) if card.agent == agent else card for card in reasoning]

