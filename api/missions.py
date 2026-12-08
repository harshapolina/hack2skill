"""Mission state and the agent workflow behind the API: plan, share hazards, autopilot and simulated delivery.

The route handlers in ``api/routes.py`` stay thin: they check the caller and the input, then call these functions.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic, time
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request

from agents import coordinator
from agents import dispatch_agent as dispatch
from agents import weather_agent as weather
from agents.adk_runtime import monitor_parallel
from agents.explain import PlanFacts, agent_reasoning, manifest, minutes, note_step, with_event
from agents.weather_agent import Readings
from core.models import AgentReasoning, Hazard, Order, ReliefRequest, Trace, Warehouse
from services.providers import Providers
from services.store import MockStore

log = logging.getLogger("reliefnet")

MISSION_TTL_S = 7200
"""Missions older than two hours are dropped from memory."""
MAX_MISSIONS = 128
"""Upper bound on missions held in memory at once."""
ACTIVITY_SHOWN = 18
"""Most recent activity-feed lines returned with a mission snapshot."""
ALERTS_SHOWN = 10
"""Most recent alerts returned with a mission snapshot."""
MONITOR_TIMEOUT_S = 30
"""Deadline for the parallel monitoring agents in Google live mode."""
PROGRESS_STEP = 0.25
"""Share of a simulated route covered per tick: four ticks from depot to shelter."""
HALFWAY, APPROACHING = 0.5, 0.75


@dataclass
class Mission:
    """One planned relief operation: its requests, orders, hazards and every agent's reasoning."""

    providers: Providers
    requests: list[ReliefRequest]
    orders: list[Order]
    weather: Readings
    unmatched: list[str]
    activity: list[Trace]
    explanation: str = ""
    simulation: bool = False
    revision: int = 1
    hazards: list[Hazard] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    affected: list[str] = field(default_factory=list)
    reasoning: list[AgentReasoning] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock)
    created: float = field(default_factory=monotonic)

    def snapshot(self, key: str) -> dict[str, Any]:
        """Return the current mission view for the dashboard."""
        return {
            "id": key,
            "revision": self.revision,
            "orders": self.orders,
            "weather": self.weather,
            "unmatched": self.unmatched,
            "activity": self.activity[-ACTIVITY_SHOWN:],
            "hazards": self.hazards,
            "alerts": self.alerts[-ALERTS_SHOWN:],
            "affected": self.affected,
            "explanation": self.explanation,
            "warehouses": self.warehouses,
            "requests": self.requests,
            "simulation": self.simulation,
            "reasoning": self.reasoning,
        }

    def find(self, order_id: str) -> Order | None:
        """Return the order with this ID, or None."""
        return next((order for order in self.orders if order.id == order_id), None)

    def replace(self, updated: Order) -> None:
        """Swap in a new version of one order and bump the revision, so stale approvals are refused."""
        self.orders = [updated if order.id == updated.id else order for order in self.orders]
        self.revision += 1

    @property
    def warehouses(self) -> list[Warehouse]:
        """Return the distinct warehouses used in the current plan."""
        return list({order.assignment.warehouse.id: order.assignment.warehouse for order in self.orders}.values())


def lookup(request: Request, key: str) -> Mission:
    """Read an in-process mission or return a missing-mission response."""
    with request.app.state.lock:
        mission: Mission | None = request.app.state.missions.get(key)
    if not mission:
        raise HTTPException(404, "Mission not found. Start a new mission.")
    return mission


def current_hazards(request: Request) -> list[Hazard]:
    """Load active hazards and refresh the shared in-process registry."""
    state = request.app.state
    repository = state.providers.operations
    persisted = repository.list_hazards() if not state.settings.mocks and hasattr(repository, "list_hazards") else []
    with state.lock:
        state.hazards.update((hazard.id, hazard) for hazard in persisted)
        state.hazards = {
            key: value for key, value in state.hazards.items() if value.expires_at is None or value.expires_at > time()
        }
        return list(state.hazards.values())


def share_hazard(request: Request, zone: Hazard) -> None:
    """Persist a hazard and recheck affected operational missions."""
    state = request.app.state
    repository = state.providers.operations
    if not state.settings.mocks and hasattr(repository, "save_hazard"):
        repository.save_hazard(zone)
    with state.lock:
        state.hazards[zone.id] = zone
        active = [mission for mission in state.missions.values() if state.settings.mocks or not mission.simulation]
    for mission in active:
        with mission.lock:
            record_hazard(mission, zone)


def _save_reviews(mission: Mission, changed: list[str]) -> None:
    """Persist orders that now need review, so a live store never dispatches on a blocked route."""
    if not hasattr(mission.providers.operations, "save_review"):
        return
    for row in mission.orders:
        if row.id in changed and row.status == "review_required":
            try:
                mission.providers.operations.save_review(row)
            except Exception:
                mission.alerts.append("A route needs review. Its cloud record could not be updated.")


def record_hazard(mission: Mission, zone: Hazard) -> None:
    """Update a mission hazard and recheck only the routes that cross it."""
    prior = next((item for item in mission.hazards if item.id == zone.id), None)
    if prior and prior.model_dump(exclude={"expires_at"}) == zone.model_dump(exclude={"expires_at"}):
        mission.hazards = [zone if item.id == zone.id else item for item in mission.hazards]
        return
    hazards = [
        item for item in mission.hazards if item.id != zone.id and (item.expires_at is None or item.expires_at > time())
    ] + [zone]
    orders, changed = coordinator.replan(mission.orders, zone, hazards, mission.providers)
    mission.hazards, mission.orders, mission.affected = hazards, orders, changed
    _save_reviews(mission, changed)
    mission.alerts.append(f"{zone.severity} hazard recorded. {len(changed)} intersecting routes reviewed.")
    mission.activity.append(Trace(agent="Weather & Hazard", detail=f"Recorded {zone.severity} hazard geometry."))
    mission.activity.append(
        Trace(agent="Route", detail=f"Replanned {len(changed)} affected routes. Other routes stayed in place.")
    )
    mission.reasoning = note_step(
        mission.reasoning,
        "Route",
        f"Hazard {zone.id} recorded: {len(changed)} route(s) "
        "crossed it and were re-planned; routes that avoid it were left unchanged.",
    )
    mission.revision += 1


async def _plan(
    request: Request, needs: list[ReliefRequest], drill: bool, context: dict[str, Any]
) -> tuple[Providers, list[Hazard], coordinator.Plan]:
    """Run the monitoring agents in parallel and build order proposals, without committing anything."""
    state = request.app.state
    simulation = state.settings.mocks or drill
    try:
        hazards = [] if drill else await asyncio.to_thread(current_hazards, request)
        provider = Providers(True) if simulation else state.providers
        monitored = None
        if not simulation and not state.settings.public:
            monitored = await asyncio.wait_for(
                monitor_parallel(coordinator.monitoring(provider, needs, True)), timeout=MONITOR_TIMEOUT_S
            )
        plan = await asyncio.to_thread(
            coordinator.build_plan, provider, needs, hazards, not simulation, monitored, context
        )
    except Exception:
        log.warning("plan_provider_unavailable")
        raise HTTPException(502, "Operational data was unavailable. Retry the mission.") from None
    return provider, hazards, plan


async def _explain(request: Request, mission: Mission) -> str:
    """Ask the Coordinator's reasoning engine to summarise the plan; return the engine label it used."""
    facts = [
        {
            "destination": row.assignment.request.name,
            "items": row.assignment.items,
            "vehicle": row.assignment.vehicle.id,
            "route_minutes": minutes(row.route.seconds) if row.route else None,
            "hazards_avoided": [zone.id for zone in mission.hazards] if row.route else [],
            "status": row.status,
        }
        for row in mission.orders
    ]
    try:
        engine: str
        mission.explanation, engine = await request.app.state.reasoning.explain_traced(facts)
        return engine.replace("Rule-based parser", "Rule-based summary")
    except Exception:
        log.warning("coordinator_explanation_unavailable")
        mission.explanation = f"Prepared {len(mission.orders)} order proposals."
        return "Rule-based summary"


def _store(request: Request, mission: Mission) -> str:
    """Keep the mission in memory, dropping expired ones and refusing when full."""
    state = request.app.state
    key = uuid4().hex
    with state.lock:
        for old in [
            identifier for identifier, value in state.missions.items() if monotonic() - value.created > MISSION_TTL_S
        ]:
            state.missions.pop(old)
        if len(state.missions) >= MAX_MISSIONS:
            raise HTTPException(503, "Mission capacity reached.")
        state.missions[key] = mission
        state.latest = key
    return key


async def create(
    request: Request,
    needs: list[ReliefRequest],
    alerts: list[str] | None = None,
    *,
    drill: bool = False,
    notes: dict[str, list[str]] | None = None,
    demand_engine: str = "Seeded scenario",
) -> tuple[Mission, str]:
    """Plan a new mission with shared hazards or isolated drill data."""
    state = request.app.state
    context: dict[str, Any] = {}
    provider, hazards, (orders, readings, unmatched, trace) = await _plan(request, needs, drill, context)
    mission = Mission(
        provider, needs, orders, readings, unmatched, trace, simulation=state.settings.mocks or drill, hazards=hazards
    )
    mission.alerts = alerts or []
    for zone in weather.advisory_zones(needs, mission.weather):
        if not drill:
            await asyncio.to_thread(share_hazard, request, zone)
        await asyncio.to_thread(record_hazard, mission, zone)
    coordinator_engine = await _explain(request, mission)
    mission.reasoning = agent_reasoning(
        PlanFacts(
            requests=needs,
            readings=mission.weather,
            depots=context.get("depots", []),
            trucks=context.get("trucks", []),
            orders=mission.orders,
            unmatched=mission.unmatched,
            hazards=mission.hazards,
            notes=notes or {},
            demand_engine=demand_engine,
            coordinator_engine=coordinator_engine,
        )
    )
    if getattr(state, "autopilot", False):
        autopilot(mission)
    key = _store(request, mission)
    log.info("mission_created id=%s orders=%s", key, len(mission.orders))
    return mission, key


def _autopilot_order(mission: Mission, order: Order) -> tuple[Order, bool]:
    """Approve one waiting order if every safety check passes; otherwise hold it with the reason."""
    if order.status != "awaiting_approval":
        return order, False
    try:
        committed = dispatch.approve(order, mission.hazards, "autopilot", mission.providers.operations)
    except ValueError as error:
        return with_event(order, f"Autopilot held this order for an operator: {error}"), False
    except Exception:
        log.warning("autopilot_commit_failed")
        return with_event(order, "Autopilot could not save the reservation; the order waits for an operator."), False
    return with_event(
        committed,
        "Autopilot approved: stock, capacity and hazard checks passed. Reserved "
        f"{manifest(order.assignment.items)} at {order.assignment.warehouse.name}; "
        f"{order.assignment.vehicle.id} dispatched.",
    ), True


def autopilot(mission: Mission) -> None:
    """Let the Dispatch agent approve every order that passes the safety checks; anything else waits for a person."""
    results = [_autopilot_order(mission, order) for order in mission.orders]
    mission.orders = [order for order, _ in results]
    approved = sum(done for _, done in results)
    if approved:
        try:
            mission.providers.events.flush()
        except Exception:
            mission.alerts.append("Orders saved. Event publication is pending retry.")
    mission.reasoning = note_step(
        mission.reasoning,
        "Dispatch",
        f"Autopilot on: approved {approved} of "
        f"{len(mission.orders)} order(s) that passed every stock, capacity and hazard "
        "check; any others wait for an operator.",
    )
    mission.activity.append(
        Trace(agent="Dispatch", detail=f"Autopilot dispatched {approved} order(s) without waiting.")
    )


def delivery_stage(order: Order, progress: float) -> str:
    """Describe where a simulated delivery has reached."""
    if progress >= 1:
        return (
            f"Arrived at {order.assignment.request.name}. Handed over {manifest(order.assignment.items)}; "
            f"{order.assignment.vehicle.id} is free again."
        )
    if progress >= APPROACHING:
        return f"Approaching {order.assignment.request.name}."
    if progress >= HALFWAY:
        return f"Halfway along the {order.route.source if order.route else 'planned'} route."
    return f"Loaded at {order.assignment.warehouse.name} and left the depot."


def _refresh_live(mission: Mission) -> list[Hazard]:
    """Re-read live weather and retry pending dispatch events; return new advisory zones."""
    try:
        mission.weather = weather.observe(mission.providers, mission.requests)
        advisories = weather.advisory_zones(mission.requests, mission.weather)
    except Exception:
        mission.alerts.append("A scheduled weather refresh failed.")
        advisories = []
    try:
        mission.providers.events.flush()
    except Exception:
        mission.alerts.append("A scheduled dispatch event retry failed.")
    return advisories


def _move(mission: Mission, order: Order) -> Order:
    """Move one simulated dispatched vehicle a step along its route, releasing it on arrival."""
    if order.status != "dispatched":
        return order
    progress = min(1, order.progress + PROGRESS_STEP)
    moved = with_event(
        order.model_copy(update={"progress": progress, "status": "delivered" if progress == 1 else "dispatched"}),
        delivery_stage(order, progress),
    )
    if progress == 1:
        if isinstance(mission.providers.operations, MockStore):  # simulated missions always use the demo store
            mission.providers.operations.arrive(moved)
        mission.activity.append(Trace(agent="Dispatch", detail="Simulated relief handoff confirmed."))
    return moved


def advance(mission: Mission) -> list[Hazard]:
    """Advance simulated vehicles or refresh live conditions."""
    if not mission.simulation:
        return _refresh_live(mission)
    mission.orders = [_move(mission, order) for order in mission.orders]
    return []
