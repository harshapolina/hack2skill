"""Typed domain and API models. Every input is validated here before any agent or store sees it."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Count = Annotated[int, Field(strict=True, ge=0, le=100000)]
Items = dict[Name, Count]
Priority = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
Role = Literal["admin", "operator", "driver", "viewer"]
ROLES: dict[str, int] = {"viewer": 0, "driver": 0, "operator": 1, "admin": 2}
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, min_length=5, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    ),
]


class Model(BaseModel):
    """Base for every API and domain model: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


class Point(Model):
    """A WGS-84 latitude and longitude."""

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


def without_repeats(points: list[Point]) -> list[Point]:
    """Drop consecutive duplicate points, so a path never contains a zero-length leg."""
    return [point for index, point in enumerate(points) if index == 0 or point != points[index - 1]]


class WeatherReading(TypedDict, total=False):
    """Current conditions at one site, as every weather provider reports them."""

    temperature: float | None
    condition: str
    type: str | None
    """Provider condition code (for example ``HEAVY_RAIN``); severe codes create advisory zones."""
    source: str
    precipitation: float
    time: str


class Place(TypedDict):
    """A resolved address: the point to deliver to and the label people read."""

    point: Point
    address: str
    source: NotRequired[str]


class Warehouse(Model):
    """A relief depot and the stock it holds, by catalog item."""

    id: Name
    name: Name
    location: Point
    stock: Items


class Vehicle(Model):
    """A delivery vehicle, its last GPS fix and how many supply units it carries."""

    id: Name
    location: Point
    capacity: Count
    available: bool
    updated_at: int | None = Field(default=None, ge=0)


class ReliefRequest(Model):
    """One shelter's need: where, how many people, which supplies and how urgent."""

    id: Name
    name: Name
    location: Point
    people: Count
    items: Annotated[list[Name], Field(min_length=1, max_length=8)]
    priority: Priority
    quantities: Items | None = None

    @model_validator(mode="after")
    def valid_demand(self) -> "ReliefRequest":
        """Require people, unique items and quantities that match the items."""
        if not self.people or len(set(self.items)) != len(self.items):
            raise ValueError("Requests need people and unique item names.")
        if self.quantities is not None and (
            set(self.quantities) != set(self.items) or not all(self.quantities.values())
        ):
            raise ValueError("Quantities must be positive and match the requested items.")
        return self


class Scenario(Model):
    """A batch of relief requests planned together."""

    requests: Annotated[list[ReliefRequest], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def unique_requests(self) -> "Scenario":
        """Require unique request IDs."""
        if len({item.id for item in self.requests}) != len(self.requests):
            raise ValueError("Relief request IDs must be unique.")
        return self


class Hazard(Model):
    """A reported flood, closure or weather advisory, as a circle or polygon."""

    id: Name
    center: Point
    radius_m: int = Field(ge=1, le=50000)
    polygon: Annotated[list[Point], Field(min_length=3, max_length=100)] | None = None
    severity: Literal["HIGH", "CRITICAL"] = "HIGH"
    weather_advisory: bool = False
    expires_at: int | None = Field(default=None, ge=1)


class Route(Model):
    """A road path with its travel time, length and the service that produced it."""

    path: Annotated[list[Point], Field(min_length=1, max_length=20000)]
    seconds: int = Field(ge=0)
    meters: int = Field(ge=0)
    source: Name

    @model_validator(mode="after")
    def normalize_geometry(self) -> "Route":
        """Drop repeated points and require movement for a non-zero route."""
        self.path = without_repeats(self.path)
        if len(self.path) == 1 and (self.meters or self.seconds):
            raise ValueError("A moving route needs two distinct consecutive positions.")
        return self


class Candidate(Model):
    """One vehicle and depot pairing the matcher compared."""

    vehicle: Name
    capacity: Count
    depot: Name
    to_depot_m: int = Field(ge=0)
    to_shelter_m: int = Field(ge=0)
    trip_m: int = Field(ge=0)
    load: Count
    completes: bool
    chosen: bool


class AssignmentReason(Model):
    """Why the matcher picked this vehicle and depot."""

    reason: str = Field(max_length=400)
    considered: int = Field(ge=0)
    candidates: Annotated[list[Candidate], Field(max_length=5)] = Field(default_factory=list)


class Assignment(Model):
    """The vehicle, depot and quantities chosen for one request."""

    request: ReliefRequest
    vehicle: Vehicle
    warehouse: Warehouse
    items: Items
    why: AssignmentReason | None = None


class TimelineEntry(Model):
    """One timestamped event in an order's life."""

    at: int = Field(ge=0)
    event: str = Field(max_length=300)


class AgentReasoning(Model):
    """What one agent received, how it reasoned, and what it decided."""

    agent: Name
    role: str = Field(max_length=120)
    engine: Name
    inputs: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    output: str = Field(max_length=600)


class Order(Model):
    """A proposed or approved delivery and its timestamped log."""

    id: Name
    assignment: Assignment
    route: Route | None
    status: Literal["awaiting_approval", "held", "approved", "dispatched", "delivered", "review_required", "rejected"]
    progress: float = Field(default=0, ge=0, le=1)
    timeline: list[TimelineEntry] = Field(default_factory=list)


class Approval(Model):
    """An operator decision tied to the plan revision they reviewed."""

    revision: int = Field(ge=1)
    confirmed: Literal[True]


class Trace(Model):
    """One line in the agent activity feed."""

    agent: Name
    detail: str


class RequestText(Model):
    """A free-text field report plus an optional address or device location."""

    text: str = Field(min_length=1, max_length=600)
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)] | None = None
    location: Point | None = None  # Device GPS fix; takes precedence over any address.
    location_label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None


class UserView(Model):
    """An account as the API exposes it: never the password hash."""

    email: Email
    name: Name
    role: Role


class LoginInput(Model):
    """Sign-in credentials."""

    email: Email
    password: str = Field(min_length=1, max_length=200)


class NewUser(Model):
    """An admin's request to create an account."""

    email: Email
    name: Name
    role: Role
    password: str = Field(min_length=10, max_length=200)


class RoleChange(Model):
    """An admin's request to change an account's role."""

    role: Role


class ExtractedDemand(Model):
    """What the Demand agent read from a report, validated before planning."""

    people: Count
    location_text: str = Field(max_length=120)
    items: Annotated[list[Name], Field(max_length=8)]
    priority: Priority
    quantities: Items | None = None
    reported_hazards: Annotated[list[Name], Field(max_length=8)] = Field(default_factory=list)
