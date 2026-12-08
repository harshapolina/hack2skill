import asyncio
import logging
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic, time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from agents import coordinator
from agents import dispatch_agent as dispatch
from agents import weather_agent as weather
from agents.adk_runtime import monitor_parallel
from agents.explain import agent_reasoning, demand_notes, manifest, note_step, with_event
from core.models import (
    AgentReasoning,
    Approval,
    Hazard,
    Model,
    Order,
    ReliefRequest,
    RequestText,
    Trace,
    Warehouse,
)
from core.region import SERVICE_AREA, in_service_area
from core.seed import FLOOD, scenario
from services.providers import Providers

from .demo import DEMO_ACCOUNTS, DEMO_PASSWORD_HINT
from .security import require_key

router = APIRouter(prefix="/api")
log = logging.getLogger("reliefnet")


class FloodInput(Model):
    mission_id: str | None = Field(default=None, min_length=32, max_length=32)
    zone: Hazard | None = None


class AutopilotInput(Model):
    enabled: bool


class TickInput(Model):
    mission_id: str | None = Field(default=None, min_length=32, max_length=32)


@dataclass
class Mission:
    providers: Providers
    requests: list[ReliefRequest]
    orders: list[Order]
    weather: dict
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
        return {"id": key, "revision": self.revision, "orders": self.orders, "weather": self.weather,
                "unmatched": self.unmatched, "activity": self.activity[-18:], "hazards": self.hazards,
                "alerts": self.alerts[-10:], "affected": self.affected, "explanation": self.explanation,
                "warehouses": self.warehouses,
                "requests": self.requests, "simulation": self.simulation, "reasoning": self.reasoning}

    @property
    def warehouses(self) -> list[Warehouse]:
        """Return the distinct warehouses used in the current plan."""
        return list({order.assignment.warehouse.id: order.assignment.warehouse for order in self.orders}.values())


@router.get("/config")
def configuration(request: Request) -> dict[str, Any]:
    """Expose the provider mode and public browser map configuration."""
    settings = request.app.state.settings
    show_demo = settings.mocks and request.app.state.require_sign_in  # demo logins are only useful when sign-in is on
    demo = [{"email": email, "name": name, "role": role} for email, name, role in DEMO_ACCOUNTS] if show_demo else []
    return {"mock": settings.mocks, "public": settings.public, "mapKey": settings.maps_browser_key,
            "mapId": settings.maps_id, "gemini": request.app.state.reasoning.engine,
            "signIn": request.app.state.require_sign_in, "autopilot": getattr(request.app.state, "autopilot", False),
            "demoAccounts": demo, "demoPassword": DEMO_PASSWORD_HINT if show_demo else None}


def lookup(request: Request, key: str) -> Mission:
    """Read an in-process mission or return a missing-mission response."""
    with request.app.state.lock:
        mission = request.app.state.missions.get(key)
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
        state.hazards = {key: value for key, value in state.hazards.items()
                         if value.expires_at is None or value.expires_at > time()}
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


async def create(request: Request, needs: list[ReliefRequest], alerts: list[str] | None = None, *, drill: bool = False,
                 notes: dict[str, list[str]] | None = None, demand_engine: str = "Seeded scenario") -> tuple[Mission, str]:
    """Plan a new mission with shared hazards or isolated drill data."""
    state = request.app.state
    simulation = state.settings.mocks or drill
    try:
        hazards = [] if drill else await asyncio.to_thread(current_hazards, request)
        provider = Providers(True) if simulation else state.providers
        monitored = None
        if not simulation and not state.settings.public:
            monitored = await asyncio.wait_for(monitor_parallel(
                coordinator.monitoring(provider, needs, True)), timeout=30)
        context: dict[str, Any] = {}
        plan = await asyncio.to_thread(coordinator.build_plan, provider, needs, hazards, not simulation, monitored, context)
    except Exception:
        log.warning("plan_provider_unavailable")
        raise HTTPException(502, "Operational data was unavailable. Retry the mission.") from None
    mission = Mission(provider, needs, *plan, simulation=simulation, hazards=hazards)
    mission.alerts = alerts or []
    for zone in weather.advisory_zones(needs, mission.weather):
        if not drill:
            await asyncio.to_thread(share_hazard, request, zone)
        await asyncio.to_thread(record_hazard, mission, zone)
    facts = [{
        "destination": row.assignment.request.name,
        "items": row.assignment.items,
        "vehicle": row.assignment.vehicle.id,
        "route_minutes": (row.route.seconds + 59) // 60 if row.route else None,
        "hazards_avoided": [zone.id for zone in mission.hazards] if row.route else [],
        "status": row.status,
    } for row in mission.orders]
    try:
        mission.explanation, coordinator_engine = await state.reasoning.explain_traced(facts)
        coordinator_engine = coordinator_engine.replace("Rule-based parser", "Rule-based summary")
    except Exception:
        mission.explanation, coordinator_engine = f"Prepared {len(mission.orders)} order proposals.", "Rule-based summary"
        log.warning("coordinator_explanation_unavailable")
    mission.reasoning = agent_reasoning(
        requests=needs, readings=mission.weather, depots=context.get("depots", []), trucks=context.get("trucks", []),
        orders=mission.orders, unmatched=mission.unmatched, hazards=mission.hazards, notes=notes or {},
        demand_engine=demand_engine, coordinator_engine=coordinator_engine)
    if getattr(state, "autopilot", False):
        autopilot(mission)
    key = uuid4().hex
    with state.lock:
        for old in [identifier for identifier, value in state.missions.items() if monotonic() - value.created > 7200]:
            state.missions.pop(old)
        if len(state.missions) >= 128:
            raise HTTPException(503, "Mission capacity reached.")
        state.missions[key] = mission
        state.latest = key
    log.info("mission_created id=%s orders=%s", key, len(mission.orders))
    return mission, key


def autopilot(mission: Mission) -> None:
    """Let the Dispatch agent approve every order that passes the safety checks; anything else waits for a person."""
    orders, approved = [], 0
    for order in mission.orders:
        if order.status == "awaiting_approval":
            try:
                committed = dispatch.approve(order, mission.hazards, "autopilot", mission.providers.operations)
                order = with_event(committed, "Autopilot approved: stock, capacity and hazard checks passed. Reserved "
                                              f"{manifest(order.assignment.items)} at {order.assignment.warehouse.name}; "
                                              f"{order.assignment.vehicle.id} dispatched.")
                approved += 1
            except ValueError as error:
                order = with_event(order, f"Autopilot held this order for an operator: {error}")
            except Exception:
                log.warning("autopilot_commit_failed")
                order = with_event(order, "Autopilot could not save the reservation; the order waits for an operator.")
        orders.append(order)
    mission.orders = orders
    if approved:
        try:
            mission.providers.events.flush()
        except Exception:
            mission.alerts.append("Orders saved. Event publication is pending retry.")
    mission.reasoning = note_step(mission.reasoning, "Dispatch", f"Autopilot on: approved {approved} of {len(orders)} order(s) "
                                  "that passed every stock, capacity and hazard check; any others wait for an operator.")
    mission.activity.append(Trace(agent="Dispatch", detail=f"Autopilot dispatched {approved} order(s) without waiting."))


@router.post("/autopilot")
def set_autopilot(request: Request, data: AutopilotInput) -> dict[str, bool]:
    """Turn autonomous dispatch on or off for new plans (operator only)."""
    require_key(request)
    request.app.state.autopilot = data.enabled
    log.info("autopilot enabled=%s", data.enabled)
    return {"autopilot": data.enabled}


@router.post("/demo")
async def demo(request: Request) -> dict[str, Any]:
    """Start a demo mission on a mock server."""
    require_key(request)
    if not request.app.state.settings.mocks:
        raise HTTPException(409, "Enable mock mode before starting the demo.")
    mission, key = await create(request, scenario())
    return mission.snapshot(key)


@router.post("/requests")
async def new_request(request: Request, data: RequestText) -> dict[str, Any]:
    """Parse, geocode and plan an operator-submitted relief request."""
    require_key(request)
    text = "".join(character for character in data.text.strip() if character.isprintable() or character in "\n\t")
    state = request.app.state
    if data.location is not None and not in_service_area(data.location):
        raise HTTPException(422, f"This device is outside the {SERVICE_AREA} service area. "
                                 "Type a Hyderabad shelter address instead.")
    try:
        parsed, engine = await state.reasoning.extract_traced(text)
        address = data.address or (None if state.settings.public else parsed.location_text)
        if not parsed.people or not parsed.items or not (data.location or address):
            raise ValueError("Include a shelter, a headcount, and at least one supply item.")
        if data.location is not None:
            label = (data.location_label or parsed.location_text
                     or f"Exact location {data.location.lat:.4f}, {data.location.lon:.4f}")
            resolved = {"point": data.location, "address": label}
            where = f"Used the device's exact GPS position {data.location.lat:.5f}, {data.location.lon:.5f}."
        else:
            resolved = await asyncio.to_thread(state.providers.geocoder.geocode, address)
            where = f'Looked up "{address}" → {resolved["point"].lat:.4f}, {resolved["point"].lon:.4f}.'
        need = ReliefRequest(id=uuid4().hex,
                             name=resolved["address"][:60], location=resolved["point"], people=parsed.people,
                             items=parsed.items, priority=parsed.priority, quantities=parsed.quantities)
    except (ValueError, KeyError):
        raise HTTPException(422, "Provide a resolvable shelter address, headcount, and requested items.") from None
    except Exception:
        raise HTTPException(502, "Demand or geocoding provider unavailable.") from None
    alerts = ["Unverified report: " + item for item in parsed.reported_hazards]
    mission, key = await create(request, [need], alerts, notes={need.id: [*demand_notes(text, parsed, engine), where]},
                                demand_engine=engine)
    return mission.snapshot(key)


def record_hazard(mission: Mission, zone: Hazard) -> None:
    """Update a mission hazard and recheck intersecting routes."""
    prior = next((item for item in mission.hazards if item.id == zone.id), None)
    if prior and prior.model_dump(exclude={"expires_at"}) == zone.model_dump(exclude={"expires_at"}):
        mission.hazards = [zone if item.id == zone.id else item for item in mission.hazards]
        return
    hazards = [item for item in mission.hazards if item.id != zone.id and
               (item.expires_at is None or item.expires_at > time())] + [zone]
    orders, changed = coordinator.replan(mission.orders, zone, hazards, mission.providers)
    mission.hazards, mission.orders, mission.affected = hazards, orders, changed
    if hasattr(mission.providers.operations, "save_review"):
        for row in orders:
            if row.id in changed and row.status == "review_required":
                try:
                    mission.providers.operations.save_review(row)
                except Exception:
                    mission.alerts.append("A route needs review. Its cloud record could not be updated.")
    mission.alerts.append(f"{zone.severity} hazard recorded. {len(changed)} intersecting routes reviewed.")
    mission.activity.append(Trace(agent="Weather & Hazard", detail=f"Recorded {zone.severity} hazard geometry."))
    mission.activity.append(Trace(agent="Route", detail=f"Replanned {len(changed)} affected routes. Other routes stayed in place."))
    mission.reasoning = note_step(mission.reasoning, "Route", f"Hazard {zone.id} recorded: {len(changed)} route(s) crossed it "
                                  "and were re-planned; routes that avoid it were left unchanged.")
    mission.revision += 1


@router.post("/simulate/flood")
async def flood(request: Request, data: FloodInput) -> dict[str, Any]:
    """Run a flood drill without touching live field records."""
    require_key(request)
    current = lookup(request, data.mission_id) if data.mission_id else None
    if current and current.simulation:
        mission, key = current, data.mission_id
    else:
        mission, key = await create(request, scenario(), drill=True)
    with mission.lock:
        record_hazard(mission, data.zone or FLOOD)
        return mission.snapshot(key)


@router.post("/missions/{key}/hazards")
def confirmed_hazard(request: Request, key: str, zone: Hazard) -> dict[str, Any]:
    """Record a verified shared hazard from an operator."""
    require_key(request)
    mission = lookup(request, key)
    if zone.weather_advisory:
        raise HTTPException(422, "Confirmed hazard records cannot request the weather advisory exemption.")
    if mission.simulation and not request.app.state.settings.mocks:
        with mission.lock:
            record_hazard(mission, zone)
            return mission.snapshot(key)
    try:
        share_hazard(request, zone)
    except Exception:
        log.warning("hazard_registry_update_failed")
        raise HTTPException(502, "The shared hazard could not be saved. Retry shortly.") from None
    with mission.lock:
        return mission.snapshot(key)


@router.get("/missions/current")
def latest(request: Request) -> dict[str, Any]:
    """Return the most recently planned mission so read-only users can follow it."""
    require_key(request, role="viewer")
    state = request.app.state
    with state.lock:
        key = getattr(state, "latest", None)
        mission = state.missions.get(key) if key else None
    if mission is None:
        return {"mission": None}
    with mission.lock:
        return {"mission": mission.snapshot(key)}


@router.get("/missions/{key}")
def read(request: Request, key: str) -> dict[str, Any]:
    """Read a consistent mission snapshot."""
    require_key(request, role="viewer")
    mission = lookup(request, key)
    with mission.lock:
        return mission.snapshot(key)


def update_order(request: Request, key: str, order_id: str, approval: Approval, approve: bool) -> dict[str, Any]:
    """Apply an operator decision to the current order revision."""
    actor = require_key(request)
    who = actor.email if actor else "operator"
    mission = lookup(request, key)
    with mission.lock:
        if approval.revision != mission.revision:
            raise HTTPException(409, "The plan changed. Review the current revision.")
        order = next((row for row in mission.orders if row.id == order_id), None)
        if not order:
            raise HTTPException(404, "Order not found.")
        if order.status != "awaiting_approval":
            raise HTTPException(409, "This order is not awaiting approval.")
        try:
            updated = (dispatch.approve(order, mission.hazards, "operator", mission.providers.operations)
                       if approve else order.model_copy(update={"status": "rejected"}))
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        except Exception:
            raise HTTPException(502, "Stock reservation could not be saved.") from None
        load = manifest(order.assignment.items)
        updated = with_event(updated, (f"Operator approved ({who}). Reserved {load} at {order.assignment.warehouse.name}; "
                                       f"{order.assignment.vehicle.id} dispatched.") if approve
                             else f"Operator rejected this order ({who}). No stock was used.")
        if approve:
            mission.reasoning = note_step(mission.reasoning, "Dispatch", f"Approved {order.assignment.vehicle.id}: reserved "
                                          f"{load} at {order.assignment.warehouse.name} and marked the vehicle busy.")
        mission.orders = [updated if row.id == order_id else row for row in mission.orders]
        mission.revision += 1
        if approve:
            try:
                mission.providers.events.flush()
            except Exception:
                mission.alerts.append("Order saved. Event publication is pending retry.")
        mission.activity.append(Trace(agent="Dispatch", detail=f"Operator {'approved' if approve else 'rejected'} an order."))
        log.info("order_reviewed mission=%s order=%s approved=%s", key, order_id, approve)
        return mission.snapshot(key)


@router.post("/missions/{key}/orders/{order_id}/approve")
def approve(request: Request, key: str, order_id: str, data: Approval) -> dict[str, Any]:
    """Approve an order and reserve the corresponding vehicle and stock."""
    return update_order(request, key, order_id, data, True)


@router.post("/missions/{key}/orders/{order_id}/reject")
def reject(request: Request, key: str, order_id: str, data: Approval) -> dict[str, Any]:
    """Reject an order without committing its allocation."""
    return update_order(request, key, order_id, data, False)


@router.post("/missions/{key}/orders/{order_id}/handoff")
def confirm_handoff(request: Request, key: str, order_id: str, data: Approval) -> dict[str, Any]:
    """Record an operator-verified live delivery and release its vehicle."""
    require_key(request)
    mission = lookup(request, key)
    if mission.simulation:
        raise HTTPException(409, "Demo handoffs are completed by the simulator.")
    with mission.lock:
        if data.revision != mission.revision:
            raise HTTPException(409, "The plan changed. Review the latest revision.")
        order = next((row for row in mission.orders if row.id == order_id), None)
        if not order or order.status != "dispatched":
            raise HTTPException(409, "Only a dispatched order can be confirmed.")
        try:
            mission.providers.operations.confirm_delivery(order)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        except Exception:
            raise HTTPException(502, "The handoff could not be saved.") from None
        delivered = with_event(order.model_copy(update={"status": "delivered", "progress": 1}),
                               f"Handoff confirmed at {order.assignment.request.name}. {order.assignment.vehicle.id} released.")
        mission.orders = [delivered if row.id == order_id else row for row in mission.orders]
        mission.revision += 1
        mission.activity.append(Trace(agent="Dispatch", detail="Operator confirmed the live handoff. Vehicle released."))
        return mission.snapshot(key)


def delivery_stage(order: Order, progress: float) -> str:
    """Describe where a simulated delivery has reached."""
    if progress >= 1:
        return (f"Arrived at {order.assignment.request.name}. Handed over {manifest(order.assignment.items)}; "
                f"{order.assignment.vehicle.id} is free again.")
    if progress >= .75:
        return f"Approaching {order.assignment.request.name}."
    if progress >= .5:
        return f"Halfway along the {order.route.source if order.route else 'planned'} route."
    return f"Loaded at {order.assignment.warehouse.name} and left the depot."


def advance(mission: Mission) -> list[Hazard]:
    """Advance simulated vehicles or refresh live conditions."""
    if not mission.simulation:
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
    orders = []
    for order in mission.orders:
        if order.status == "dispatched":
            progress = min(1, order.progress + .25)
            order = with_event(order.model_copy(update={"progress": progress,
                                                        "status": "delivered" if progress == 1 else "dispatched"}),
                               delivery_stage(order, progress))
            if progress == 1:
                mission.providers.operations.arrive(order)
                mission.activity.append(Trace(agent="Dispatch", detail="Simulated relief handoff confirmed."))
        orders.append(order)
    mission.orders = orders
    return []


@router.post("/tick")
def tick(request: Request, data: TickInput) -> dict[str, Any]:
    """Process an operator mission refresh or an authenticated scheduler tick."""
    state = request.app.state
    require_key(request, scheduler=not bool(data.mission_id))
    if data.mission_id:
        mission = lookup(request, data.mission_id)
        with mission.lock:
            zones = advance(mission)
        for zone in zones:
            share_hazard(request, zone)
        with mission.lock:
            return mission.snapshot(data.mission_id)
    with state.lock:
        active = list(state.missions.values())
    for mission in active:
        with mission.lock:
            zones = advance(mission) if not mission.simulation or state.settings.mocks else []
        for zone in zones:
            share_hazard(request, zone)
    return {"processed": len(active)}
