"""Sessions, roles and rate limiting: signed cookies, constant-time key checks and per-client limits."""

import base64
import hashlib
import hmac
import json
import secrets
from collections import defaultdict, deque
from hmac import compare_digest
from threading import Lock
from time import monotonic, time
from typing import Any

from fastapi import HTTPException, Request, Response

from core.limits import RATE_LIMIT_CLIENTS
from core.models import ROLES, UserView

SESSION_COOKIE = "reliefnet_session"
SESSION_SECONDS = 8 * 60 * 60
"""A session lasts one eight-hour shift."""
RATE_WINDOW_S = 60
"""Rolling window the per-client request limit counts over."""
DEFAULT_RATE_LIMIT = 80
"""Requests one client may make per window."""
TOKEN_ID_BYTES = 12
SECRET_BYTES = 32
SERVICE_PRINCIPAL = UserView(email="service@reliefnet.local", name="Service key", role="operator")
OPEN_ACCESS_USER = UserView(email="team@reliefnet.local", name="Operations team", role="admin")


class Sessions:
    """Stateless HMAC-signed session tokens with server-side revocation on sign-out."""

    def __init__(self, secret: str | None = None) -> None:
        self.secret = (secret or secrets.token_urlsafe(SECRET_BYTES)).encode()
        self.revoked: dict[str, int] = {}
        self.lock = Lock()

    def _sign(self, body: bytes) -> str:
        """Return the unpadded URL-safe HMAC-SHA256 signature of a token body."""
        return base64.urlsafe_b64encode(hmac.new(self.secret, body, hashlib.sha256).digest()).decode().rstrip("=")

    def issue(self, email: str) -> str:
        """Create a token for the account that expires after one shift."""
        payload = {"sub": email, "exp": int(time()) + SESSION_SECONDS, "jti": secrets.token_urlsafe(TOKEN_ID_BYTES)}
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        return body + "." + self._sign(body.encode())

    def read(self, token: str) -> dict[str, Any] | None:
        """Return the payload of a valid, unexpired, unrevoked token."""
        body, _, signature = token.partition(".")
        if not body or not compare_digest(signature, self._sign(body.encode())):
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except ValueError:
            return None
        now = int(time())
        with self.lock:
            self.revoked = {jti: exp for jti, exp in self.revoked.items() if exp > now}
            if payload.get("jti") in self.revoked:
                return None
        return payload if isinstance(payload.get("exp"), int) and payload["exp"] > now else None

    def revoke(self, token: str) -> None:
        """Invalidate a token before its expiry (sign-out)."""
        payload = self.read(token)
        if payload:
            with self.lock:
                self.revoked[payload["jti"]] = payload["exp"]


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    """Store the session in an HttpOnly, SameSite=Strict cookie that scripts cannot read."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )


def current_user(request: Request) -> UserView | None:
    """Resolve the signed-in account from the session cookie, re-reading its role every request.

    With sign-in turned off (the default), everyone acts as the shared operations team.
    """
    if not getattr(request.app.state, "require_sign_in", True):
        return OPEN_ACCESS_USER
    payload = request.app.state.sessions.read(request.cookies.get(SESSION_COOKIE, ""))
    return request.app.state.accounts.get(payload["sub"]) if payload else None


def require_user(request: Request, role: str = "operator") -> UserView:
    """Allow a signed-in account with at least the given role, or a valid automation key."""
    user = current_user(request)
    if user is None:
        provided = request.headers.get("X-Operator-Key", "")
        expected = request.app.state.settings.operator_key
        if provided and expected and compare_digest(provided.encode(), expected.encode()):
            return SERVICE_PRINCIPAL
        raise HTTPException(401, "Sign in to continue.")
    if ROLES[user.role] < ROLES[role]:
        raise HTTPException(403, f"This action needs the {role} role.")
    return user


def require_key(request: Request, scheduler: bool = False, role: str = "operator") -> UserView | None:
    """Authorise a dashboard user, an operator automation key, or the scheduler key."""
    if not scheduler:
        return require_user(request, role)
    expected = request.app.state.settings.scheduler_key
    provided = request.headers.get("X-Operator-Key", "")
    if not expected or not compare_digest(provided.encode(), expected.encode()):
        raise HTTPException(401, "A valid access key is required.")
    return None


class RateLimit:
    """Rolling one-minute request limit per client, with a cap on how many clients are tracked."""

    def __init__(self, maximum: int = DEFAULT_RATE_LIMIT) -> None:
        self.maximum = maximum
        self.clients: defaultdict[str, deque[float]] = defaultdict(deque)
        self.lock = Lock()

    def allow(self, client: str) -> bool:
        """Allow a request within the per-client rolling limit."""
        now = monotonic()
        with self.lock:
            for key in list(self.clients):
                samples = self.clients[key]
                while samples and samples[0] <= now - RATE_WINDOW_S:
                    samples.popleft()
                if not samples:
                    del self.clients[key]
            if client not in self.clients and len(self.clients) >= RATE_LIMIT_CLIENTS:
                return False
            samples = self.clients[client]
            if len(samples) >= self.maximum:
                return False
            samples.append(now)
            return True
