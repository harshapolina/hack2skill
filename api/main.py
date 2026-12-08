"""FastAPI application: request limits, security headers, compression, static dashboard and JSON logging."""

import json
import logging
import os
from pathlib import Path
from threading import Lock
from typing import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from core.config import Settings
from services.accounts import AccountStore
from services.providers import Providers, PublicProviders
from services.reasoning import select_reasoning

from .auth import router as auth_router
from .demo import bootstrap_accounts
from .field import router as field_router
from .routes import router
from .security import RateLimit, Sessions

WEB = Path(__file__).resolve().parents[1] / "web"
MAX_BODY_BYTES = 32768


def rejected(request: Request, rate: RateLimit) -> JSONResponse | None:
    """Refuse API calls that are rate limited, oversized or not JSON (non-JSON POSTs also block cross-site forms)."""
    if not request.url.path.startswith("/api/"):
        return None
    if not rate.allow(request.client.host if request.client else "local"):
        return JSONResponse({"detail": "Try again in a minute."}, status_code=429)
    if request.method != "POST":
        return None
    raw = request.headers.get("content-length", "")
    if not raw.isdecimal() or int(raw) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Body size limit is 32 KB."}, status_code=413)
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        return JSONResponse({"detail": "Expected JSON."}, status_code=415)
    return None


def create_app(settings: Settings | None = None, maximum: int = 80) -> FastAPI:
    """Build a ReliefNet application with the selected service providers."""
    settings = settings or Settings.from_env()
    app = FastAPI(title="ReliefNet", version="1.0")
    app.state.settings = settings
    app.state.lock = Lock()
    app.state.missions = {}
    app.state.hazards = {}
    app.state.providers = (PublicProviders(os.getenv("RELIEFNET_DB_PATH", ".reliefnet-public.sqlite3")) if settings.public
                           else Providers(settings.mocks, settings.project, os.getenv("GOOGLE_MAPS_API_KEY")))
    app.state.reasoning = select_reasoning(settings)
    app.state.accounts = AccountStore(os.getenv("RELIEFNET_ACCOUNTS_DB") or (":memory:" if settings.mocks else ".reliefnet-accounts.sqlite3"))
    app.state.sessions = Sessions(os.getenv("SESSION_SECRET"))
    # Sign-in is off by default: the dashboard opens straight in. Set REQUIRE_SIGN_IN=true for shared deployments.
    app.state.require_sign_in = os.getenv("REQUIRE_SIGN_IN", "").lower() in {"1", "true", "yes"}
    bootstrap_accounts(app.state.accounts, settings)
    rate = RateLimit(maximum)
    app.include_router(auth_router)
    app.include_router(router)
    app.include_router(field_router)
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    maps = "; script-src 'self' https://maps.googleapis.com https://maps.gstatic.com; "
    maps += "img-src 'self' data: blob: https://maps.googleapis.com https://maps.gstatic.com https://*.google.com; "
    maps += "style-src 'self' 'unsafe-inline'; connect-src 'self' https://maps.googleapis.com https://maps.gstatic.com"

    @app.middleware("http")
    async def protections(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Apply request limits, rate limiting and response headers."""
        response = rejected(request, rate) or await call_next(request)
        policy = "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        response.headers["Content-Security-Policy"] = policy + (maps if settings.maps_browser_key else "")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        # Assets revalidate with ETags (cheap 304s, never stale after a deploy); API data and pages are never stored.
        response.headers["Cache-Control"] = "no-cache" if request.url.path.startswith("/assets/") else "no-store"
        return response

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        """Serve the operator dashboard."""
        return FileResponse(WEB / "index.html")

    @app.get("/driver", include_in_schema=False)
    def driver() -> FileResponse:
        """Serve the driver GPS sharing page."""
        return FileResponse(WEB / "driver.html")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        """Return application health and the selected provider mode."""
        return {"status": "ok", "mode": "mock" if settings.mocks else "public" if settings.public else "live"}

    return app


class JsonLog(logging.Formatter):
    """One JSON object per line, in the shape Cloud Logging reads (severity + message)."""

    def format(self, record: logging.LogRecord) -> str:
        """Format an application log entry as structured JSON."""
        return json.dumps({"severity": record.levelname, "message": record.getMessage()})


handler = logging.StreamHandler()
handler.setFormatter(JsonLog())
logger = logging.getLogger("reliefnet")
logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False
app = create_app()
