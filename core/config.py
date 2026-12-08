"""Runtime settings read once from environment variables."""

from dataclasses import dataclass
from os import getenv

from .limits import MIN_SECRET_LENGTH


@dataclass(frozen=True)
class Settings:
    """Which providers to use and the keys that guard automation endpoints."""

    mocks: bool
    operator_key: str
    scheduler_key: str
    project: str
    maps_browser_key: str
    public: bool = False
    maps_id: str = "DEMO_MAP_ID"

    @classmethod
    def from_env(cls) -> "Settings":
        """Read settings from the environment, refusing live mode without a strong operator key."""
        forced_mock = getenv("USE_MOCKS", "").lower() == "true"
        public = not forced_mock and getenv("LIVE_PROVIDER", "").lower() == "public"
        mock = forced_mock or (
            not public
            and not all(
                getenv(key) for key in ("GOOGLE_CLOUD_PROJECT", "GOOGLE_API_KEY", "GOOGLE_MAPS_API_KEY", "PUBSUB_TOPIC")
            )
        )
        operator_key = getenv("OPERATOR_KEY", "")
        if not mock and len(operator_key) < MIN_SECRET_LENGTH:
            raise ValueError("Live mode requires a private OPERATOR_KEY of at least 24 characters.")
        return cls(
            mock,
            operator_key,
            getenv("SCHEDULER_KEY", ""),
            getenv("GOOGLE_CLOUD_PROJECT", ""),
            "" if mock or public else getenv("GOOGLE_MAPS_BROWSER_KEY", ""),
            public,
            getenv("GOOGLE_MAPS_MAP_ID") or "DEMO_MAP_ID",
        )
