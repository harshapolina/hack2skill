"""Authenticated field records, live weather and scoped driver GPS updates."""

import re
from hmac import compare_digest, digest
from time import time
from typing import Annotated, Any, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, StringConstraints

from core.models import Count, Model, Name, Point, Warehouse
from services.providers import Providers
from services.store import FieldStore

from .security import require_key

router = APIRouter(prefix="/api/live")
RECORD_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}"
RecordID = Annotated[str, StringConstraints(pattern=rf"^{RECORD_ID_PATTERN}$")]
DRIVER_TOKEN = re.compile(rf"({RECORD_ID_PATTERN})\.(\d{{1,12}})\.([a-f0-9]{{64}})")
"""Driver link token: vehicle ID, expiry (Unix seconds) and HMAC-SHA256 signature."""
GPS_WINDOW_SECONDS = 8 * 60 * 60
"""A driver link is valid for one eight-hour shift."""
MAX_GPS_AGE_S = 90
"""A GPS reading older than this when it arrives is refused as stale."""
MAX_CLOCK_SKEW_S = 15
"""How far ahead of the server clock a device timestamp may be."""
MAX_GPS_ACCURACY_M = 500
MAX_STOCK_LINES = 20


class DepotInput(Model):
    """A new depot with verified stock."""

    id: RecordID
    name: Name
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]
    stock: Annotated[dict[Name, Count], Field(min_length=1, max_length=MAX_STOCK_LINES)]


class VehicleInput(Model):
    """A new vehicle and how many supply units it carries."""

    id: RecordID
    capacity: Annotated[int, Field(strict=True, ge=1, le=100000)]


class GPSInput(Model):
    """One GPS fix sent from a driver's phone."""

    location: Point
    accuracy_m: float = Field(ge=0, le=MAX_GPS_ACCURACY_M)
    observed_at: float = Field(gt=0)


class LocationInput(Model):
    """An address to look up before planning."""

    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]


def live_only(request: Request) -> Providers:
    """Return live providers or reject the field operation."""
    if request.app.state.settings.mocks:
        raise HTTPException(409, "Live providers are not enabled. Start keyless live mode or configure Google Cloud.")
    providers: Providers = request.app.state.providers
    return providers


def field_store(providers: Providers) -> FieldStore:
    """Live providers always use a field store (SQLite or Firestore), which keeps depots, vehicles and GPS."""
    return cast("FieldStore", providers.operations)


def signature(secret: str, identifier: str, expiry: int) -> str:
    """Sign a vehicle-scoped driver link with its expiry."""
    message = f"reliefnet-gps-v1:{identifier}:{expiry}"
    return digest(secret.encode(), message.encode(), "sha256").hex()


def driver_identity(request: Request) -> str:
    """Validate a driver link and return its vehicle ID."""
    token = request.headers.get("X-Driver-Token", "")
    match = DRIVER_TOKEN.fullmatch(token)
    key = request.app.state.settings.operator_key
    if not match or not key:
        raise HTTPException(401, "A valid driver link is required.")
    identifier, stamp, signed = match.groups()
    expiry = int(stamp)
    if expiry <= int(time()) or not compare_digest(signed, signature(key, identifier, expiry)):
        raise HTTPException(401, "This driver link is invalid or expired.")
    return identifier


def record_error(error: Exception) -> HTTPException:
    """Translate expected field data errors into HTTP responses."""
    if isinstance(error, KeyError):
        return HTTPException(404, "Vehicle record was not found.")
    if isinstance(error, ValueError):
        return HTTPException(409, str(error))
    return HTTPException(502, "A field-data service is temporarily unavailable. Try again shortly.")


@router.get("/field")
def field_records(request: Request) -> dict[str, Any]:
    """Return field inventory, vehicles and the server clock."""
    require_key(request)
    providers = live_only(request)
    try:
        return {"vehicles": providers.fleet(), "warehouses": providers.inventory(), "server_time": int(time())}
    except Exception as error:
        raise record_error(error) from None


@router.post("/location")
def locate(request: Request, data: LocationInput) -> dict[str, Any]:
    """Geocode a public location and retrieve its weather."""
    require_key(request)
    providers = live_only(request)
    try:
        resolved = providers.geocoder.geocode(data.address)
        readings = providers.weather([resolved["point"]])
        return {**resolved, "weather": readings[0]}
    except Exception as error:
        raise record_error(error) from None


@router.post("/warehouses")
def create_warehouse(request: Request, data: DepotInput) -> dict[str, Any]:
    """Store a geocoded warehouse with operator-confirmed inventory."""
    require_key(request)
    providers = live_only(request)
    try:
        resolved = providers.geocoder.geocode(data.address)
        depot = Warehouse(id=data.id, name=data.name, location=resolved["point"], stock=data.stock)
        field_store(providers).create_warehouse(depot)
        return {"warehouse": depot, "address": resolved["address"]}
    except Exception as error:
        raise record_error(error) from None


@router.post("/vehicles")
def register_vehicle(request: Request, data: VehicleInput) -> dict[str, str]:
    """Register a vehicle awaiting its first GPS position."""
    require_key(request)
    providers = live_only(request)
    try:
        field_store(providers).register_vehicle(data.id, data.capacity)
    except Exception as error:
        raise record_error(error) from None
    return {"id": data.id, "status": "Awaiting GPS"}


@router.post("/vehicles/{identifier}/driver-link")
def driver_link(request: Request, identifier: RecordID) -> dict[str, Any]:
    """Give an operator a short-lived link scoped to one vehicle."""
    require_key(request)
    providers = live_only(request)
    try:
        field_store(providers).require_vehicle(identifier)
    except Exception as error:
        raise record_error(error) from None
    expiry = int(time()) + GPS_WINDOW_SECONDS
    token = signature(request.app.state.settings.operator_key, identifier, expiry)
    return {"path": f"/driver#{identifier}.{expiry}.{token}", "expires_at": expiry}


@router.post("/gps")
def gps(request: Request, data: GPSInput) -> dict[str, Any]:
    """Validate and store a signed fresh vehicle GPS reading."""
    providers = live_only(request)
    identifier = driver_identity(request)
    now = int(time())
    observed = int(data.observed_at)
    if not now - MAX_GPS_AGE_S <= observed <= now + MAX_CLOCK_SKEW_S:
        raise HTTPException(422, "This GPS reading is stale or the device clock is incorrect.")
    try:
        field_store(providers).record_position(identifier, data.location, min(observed, now))
    except Exception as error:
        raise record_error(error) from None
    return {"vehicle": identifier, "updated_at": min(observed, now), "accuracy_m": data.accuracy_m}
