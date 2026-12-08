from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Count = Annotated[int, Field(strict=True, ge=0, le=100000)]
Items = dict[Name, Count]
Priority = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
Role = Literal["admin", "operator", "driver", "viewer"]
ROLES: dict[str, int] = {"viewer": 0, "driver": 0, "operator": 1, "admin": 2}
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=5, max_length=120,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(Model):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Warehouse(Model):
    id: Name
    name: Name
    location: Point
    stock: Items


class Vehicle(Model):
    id: Name
    location: Point
    capacity: Count
    available: bool
    updated_at: int | None = Field(default=None, ge=0)


class ReliefRequest(Model):
    id: Name
    name: Name
    location: Point
    people: Count
    items: Annotated[list[Name], Field(min_length=1, max_length=8)]
    priority: Priority
    quantities: Items | None = None

    @model_validator(mode="after")
    def valid_demand(self):
        if not self.people or len(set(self.items)) != len(self.items):
            raise ValueError("Requests need people and unique item names.")
        if self.quantities is not None and (set(self.quantities) != set(self.items) or not all(self.quantities.values())):
            raise ValueError("Quantities must be positive and match the requested items.")
        return self


class Scenario(Model):
    requests: Annotated[list[ReliefRequest], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def unique_requests(self):
        if len({item.id for item in self.requests}) != len(self.requests):
            raise ValueError("Relief request IDs must be unique.")
        return self


class Hazard(Model):
    id: Name
    center: Point
    radius_m: int = Field(ge=1, le=50000)
    polygon: Annotated[list[Point], Field(min_length=3, max_length=100)] | None = None
    severity: Literal["HIGH", "CRITICAL"] = "HIGH"
    weather_advisory: bool = False
    expires_at: int | None = Field(default=None, ge=1)


class Route(Model):
    path: Annotated[list[Point], Field(min_length=1, max_length=20000)]
    seconds: int = Field(ge=0)
    meters: int = Field(ge=0)
    source: Name

    @model_validator(mode="after")
    def normalize_geometry(self):
        self.path = [point for index, point in enumerate(self.path) if index == 0 or point != self.path[index - 1]]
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
    id: Name
    assignment: Assignment
    route: Route | None
    status: Literal["awaiting_approval", "held", "approved", "dispatched", "delivered", "review_required", "rejected"]
    progress: float = Field(default=0, ge=0, le=1)
    timeline: list[TimelineEntry] = Field(default_factory=list)


class Approval(Model):
    revision: int = Field(ge=1)
    confirmed: Literal[True]


class Trace(Model):
    agent: Name
    detail: str


class RequestText(Model):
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
    email: Email
    password: str = Field(min_length=1, max_length=200)


class NewUser(Model):
    email: Email
    name: Name
    role: Role
    password: str = Field(min_length=10, max_length=200)


class RoleChange(Model):
    role: Role


class ExtractedDemand(Model):
    people: Count
    location_text: str = Field(max_length=120)
    items: Annotated[list[Name], Field(max_length=8)]
    priority: Priority
    quantities: Items | None = None
    reported_hazards: Annotated[list[Name], Field(max_length=8)] = Field(default_factory=list)
