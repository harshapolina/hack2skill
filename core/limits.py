"""Operational limits shared by the planner, the stores and the API.

Keeping them in one place means a reviewer can see every tunable threshold at a glance, and the SQLite, Firestore and
in-memory paths can never drift apart.
"""

METRES_PER_DEGREE = 111195
"""Length of one degree of latitude on the mean Earth sphere."""

GPS_MAX_AGE_S = 900
"""A vehicle position older than 15 minutes is too stale to plan or approve a dispatch."""

VEHICLE_DRIFT_M = 100
"""How far a vehicle may move between planning and approval before the plan must be redone."""

DESTINATION_ADVISORY_M = 200
"""A weather advisory entirely within this distance of the shelter is local weather, not a road closure."""

RATE_LIMIT_CLIENTS = 2048
"""Distinct clients tracked by the rate limiter before new ones are refused."""

MIN_SECRET_LENGTH = 24
"""Shortest operator or automation key accepted in live mode."""

MIN_SESSION_SECRET_LENGTH = 32
"""Shortest session-signing secret accepted in live mode."""


def gps_is_fresh(updated_at: int | None, now: float) -> bool:
    """Check that a vehicle's last GPS fix exists and is no older than GPS_MAX_AGE_S."""
    return updated_at is not None and 0 <= now - updated_at <= GPS_MAX_AGE_S
