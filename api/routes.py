"""HTTP routes for missions, requests, hazards, approvals and the simulator.

Each handler checks the caller's role, validates input with a strict model, then calls the mission workflow in
``api/missions.py``. Errors are returned as short, generic messages: provider details never reach the client.
"""

import asyncio
import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from agents import dispatch_agent as dispatch
from agents.explain import demand_notes, manifest, note_step, with_event
from core.models import Approval, ExtractedDemand, Hazard, Model, Order, Place, ReliefRequest, RequestText, Trace
from core.region import SERVICE_AREA, in_service_area
from core.seed import FLOOD, scenario

from .demo import DEMO_ACCOUNTS, DEMO_PASSWORD_HINT
from .field import field_store
from .missions import Mission, advance, create, lookup, record_hazard, share_hazard
from .security import require_key

router = APIRouter(prefix="/api")
log = logging.getLogger("reliefnet")
MISSION_ID_LENGTH = 32
"""Mission keys are UUID4 hex strings."""
MAX_NAME_LENGTH = 60
"""Longest shelter name a request keeps (the ``Name`` field limit)."""
MissionID = Field(default=None, min_length=MISSION_ID_LENGTH, max_length=MISSION_ID_LENGTH)

__all__ = ["Mission", "router"]


class FloodInput(Model):
    """Run the flood drill on a mission, optionally with a custom zone."""

    mission_id: str | None = MissionID
    zone: Hazard | None = None


class AutopilotInput(Model):
    """Turn autonomous dispatch on or off."""

    enabled: bool


class TickInput(Model):
    """Refresh one mission, or every mission when the scheduler calls without an ID."""

    mission_id: str | None = MissionID


@router.get("/config")
def configuration(request: Request) -> dict[str, Any]:
    """Expose the provider mode and public browser map configuration."""
    settings = request.app.state.settings
    show_demo = settings.mocks and request.app.state.require_sign_in  # demo logins are only useful when sign-in is on
    demo = [{"email": email, "name": name, "role": role} for email, name, role in DEMO_ACCOUNTS] if show_demo else []
    return {
        "mock": settings.mocks,
        "public": settings.public,
        "mapKey": settings.maps_browser_key,
        "mapId": settings.maps_id,
        "gemini": request.app.state.reasoning.engine,
        "signIn": request.app.state.require_sign_in,
        "autopilot": getattr(request.app.state, "autopilot", False),
        "demoAccounts": demo,
        "demoPassword": DEMO_PASSWORD_HINT if show_demo else None,
    }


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


async def _locate(request: Request, data: RequestText, parsed: ExtractedDemand) -> tuple[Place, str]:
    """Resolve the shelter from the device GPS fix or by geocoding the address; explain which was used."""
    if data.location is not None:
        label = (
            data.location_label
            or parsed.location_text
            or f"Exact location {data.location.lat:.4f}, {data.location.lon:.4f}"
        )
        return (
            {"point": data.location, "address": label},
            f"Used the device's exact GPS position {data.location.lat:.5f}, {data.location.lon:.5f}.",
        )
    address = data.address or (None if request.app.state.settings.public else parsed.location_text)
    resolved = await asyncio.to_thread(request.app.state.providers.geocoder.geocode, address)
    return resolved, f'Looked up "{address}" → {resolved["point"].lat:.4f}, {resolved["point"].lon:.4f}.'


def printable(text: str) -> str:
    """Strip control characters from an untrusted report, keeping line breaks and tabs."""
    return "".join(character for character in text.strip() if character.isprintable() or character in "\n\t")


def _complete(data: RequestText, parsed: ExtractedDemand, public: bool) -> bool:
    """Check that the report names people, supplies and somewhere to deliver them."""
    address = data.address or (None if public else parsed.location_text)
    return bool(parsed.people and parsed.items and (data.location or address))


@router.post("/requests")
async def new_request(request: Request, data: RequestText) -> dict[str, Any]:
    """Parse, geocode and plan an operator-submitted relief request."""
    require_key(request)
    text = printable(data.text)
    if data.location is not None and not in_service_area(data.location):
        raise HTTPException(
            422, f"This device is outside the {SERVICE_AREA} service area. Type a Hyderabad shelter address instead."
        )
    try:
        parsed, engine = await request.app.state.reasoning.extract_traced(text)
        if not _complete(data, parsed, request.app.state.settings.public):
            raise ValueError("Include a shelter, a headcount, and at least one supply item.")
        resolved, where = await _locate(request, data, parsed)
        need = ReliefRequest(
            id=uuid4().hex,
            name=resolved["address"][:MAX_NAME_LENGTH],
            location=resolved["point"],
            people=parsed.people,
            items=parsed.items,
            priority=parsed.priority,
            quantities=parsed.quantities,
        )
    except (ValueError, KeyError):
        raise HTTPException(422, "Provide a resolvable shelter address, headcount, and requested items.") from None
    except Exception:
        raise HTTPException(502, "Demand or geocoding provider unavailable.") from None
    alerts = ["Unverified report: " + item for item in parsed.reported_hazards]
    mission, key = await create(
        request, [need], alerts, notes={need.id: [*demand_notes(text, parsed, engine), where]}, demand_engine=engine
    )
    return mission.snapshot(key)


@router.post("/simulate/flood")
async def flood(request: Request, data: FloodInput) -> dict[str, Any]:
    """Run a flood drill without touching live field records."""
    require_key(request)
    current = lookup(request, data.mission_id) if data.mission_id else None
    if current and current.simulation and data.mission_id:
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


def _waiting_order(mission: Mission, approval: Approval, order_id: str) -> Order:
    """Find an order still awaiting a decision on the revision the operator reviewed."""
    if approval.revision != mission.revision:
        raise HTTPException(409, "The plan changed. Review the current revision.")
    order = mission.find(order_id)
    if not order:
        raise HTTPException(404, "Order not found.")
    if order.status != "awaiting_approval":
        raise HTTPException(409, "This order is not awaiting approval.")
    return order


def _decide(mission: Mission, order: Order, approve: bool, who: str) -> Order:
    """Commit an approval through the Dispatch agent, or reject without using stock; log who decided."""
    try:
        updated = (
            dispatch.approve(order, mission.hazards, "operator", mission.providers.operations)
            if approve
            else order.model_copy(update={"status": "rejected"})
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except Exception:
        raise HTTPException(502, "Stock reservation could not be saved.") from None
    if not approve:
        return with_event(updated, f"Operator rejected this order ({who}). No stock was used.")
    load = manifest(order.assignment.items)
    mission.reasoning = note_step(
        mission.reasoning,
        "Dispatch",
        f"Approved {order.assignment.vehicle.id}: reserved "
        f"{load} at {order.assignment.warehouse.name} and marked the vehicle busy.",
    )
    return with_event(
        updated,
        f"Operator approved ({who}). Reserved {load} at {order.assignment.warehouse.name}; "
        f"{order.assignment.vehicle.id} dispatched.",
    )


def update_order(request: Request, key: str, order_id: str, approval: Approval, approve: bool) -> dict[str, Any]:
    """Apply an operator decision to the current order revision."""
    actor = require_key(request)
    who = actor.email if actor else "operator"
    mission = lookup(request, key)
    with mission.lock:
        order = _waiting_order(mission, approval, order_id)
        mission.replace(_decide(mission, order, approve, who))
        if approve:
            try:
                mission.providers.events.flush()
            except Exception:
                mission.alerts.append("Order saved. Event publication is pending retry.")
        mission.activity.append(
            Trace(agent="Dispatch", detail=f"Operator {'approved' if approve else 'rejected'} an order.")
        )
        log.info("order_reviewed mission=%s order=%s approved=%s", key, order_id, approve)
        return mission.snapshot(key)


@router.post("/missions/{key}/orders/{order_id}/approve")
def approve(request: Request, key: str, order_id: str, data: Approval) -> dict[str, Any]:
    """Approve an order and reserve the corresponding vehicle and stock."""
    return update_order(request, key, order_id, data, approve=True)


@router.post("/missions/{key}/orders/{order_id}/reject")
def reject(request: Request, key: str, order_id: str, data: Approval) -> dict[str, Any]:
    """Reject an order without committing its allocation."""
    return update_order(request, key, order_id, data, approve=False)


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
        order = mission.find(order_id)
        if not order or order.status != "dispatched":
            raise HTTPException(409, "Only a dispatched order can be confirmed.")
        try:
            field_store(mission.providers).confirm_delivery(order)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        except Exception:
            raise HTTPException(502, "The handoff could not be saved.") from None
        delivered = with_event(
            order.model_copy(update={"status": "delivered", "progress": 1}),
            f"Handoff confirmed at {order.assignment.request.name}. {order.assignment.vehicle.id} released.",
        )
        mission.replace(delivered)
        mission.activity.append(
            Trace(agent="Dispatch", detail="Operator confirmed the live handoff. Vehicle released.")
        )
        return mission.snapshot(key)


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
