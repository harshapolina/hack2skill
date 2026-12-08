"""Sign-in, sign-out and admin account management."""

import logging
import re
from http import HTTPStatus
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from core.models import LoginInput, Model, NewUser, RoleChange, UserView
from services.reasoning import GEMINI_REST, FallbackReasoning, GeminiRestReasoning, MockReasoning

from .security import SESSION_COOKIE, current_user, require_user, set_session_cookie

router = APIRouter(prefix="/api")
log = logging.getLogger("reliefnet")


@router.post("/auth/login")
def login(request: Request, response: Response, data: LoginInput) -> dict[str, Any]:
    """Verify credentials and start a session."""
    try:
        user = request.app.state.accounts.verify(data.email, data.password)
    except PermissionError as error:
        log.warning("login_failed")
        raise HTTPException(401, str(error)) from None
    set_session_cookie(request, response, request.app.state.sessions.issue(user.email))
    log.info("login role=%s", user.role)
    return {"user": user}


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    """End the session and revoke its token."""
    request.app.state.sessions.revoke(request.cookies.get(SESSION_COOKIE, ""))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"signed_out": True}


@router.get("/auth/me")
def me(request: Request) -> dict[str, UserView | None]:
    """Return the signed-in account, or null."""
    return {"user": current_user(request)}


@router.get("/users")
def list_users(request: Request) -> dict[str, list[UserView]]:
    """List accounts (admin only)."""
    require_user(request, "admin")
    return {"users": request.app.state.accounts.list()}


@router.post("/users")
def create_user(request: Request, data: NewUser) -> dict[str, UserView]:
    """Create an account (admin only)."""
    require_user(request, "admin")
    try:
        user = request.app.state.accounts.create(data.email, data.name, data.role, data.password)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    log.info("user_created role=%s", user.role)
    return {"user": user}


@router.post("/users/{email}/role")
def change_role(request: Request, email: str, data: RoleChange) -> dict[str, UserView]:
    """Change an account's role (admin only). Admins cannot demote themselves."""
    actor = require_user(request, "admin")
    if email.casefold() == actor.email and data.role != "admin":
        raise HTTPException(409, "You cannot remove your own admin role.")
    try:
        return {"user": request.app.state.accounts.set_role(email, data.role)}
    except KeyError:
        raise HTTPException(404, "Account not found.") from None


@router.post("/users/{email}/delete")
def delete_user(request: Request, email: str) -> dict[str, bool]:
    """Delete an account (admin only). Admins cannot delete themselves."""
    actor = require_user(request, "admin")
    if email.casefold() == actor.email:
        raise HTTPException(409, "You cannot delete your own account.")
    try:
        request.app.state.accounts.delete(email)
    except KeyError:
        raise HTTPException(404, "Account not found.") from None
    return {"deleted": True}


class GeminiKey(Model):
    """A Gemini API key to switch the reasoning engine on; empty switches back to rules."""

    key: str = Field(default="", max_length=200)


async def gemini_accepts(reasoning: GeminiRestReasoning) -> bool:
    """Ask Google whether the key can read the model, without spending a generation."""
    url = GEMINI_REST.format(model=reasoning.model).removesuffix(":generateContent")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(url, headers={"x-goog-api-key": reasoning.key})
    return bool(response.status_code == HTTPStatus.OK)


@router.post("/ai/gemini")
async def connect_gemini(request: Request, data: GeminiKey) -> dict[str, str]:
    """Switch the Demand and Coordinator agents to Gemini at runtime (admin only), or back to rules with an empty key.

    The key stays in server memory for this process. It is never stored, logged or returned.
    """
    require_user(request, "admin")
    key = data.key.strip()
    if not key:
        request.app.state.reasoning = MockReasoning()
        log.info("gemini_disconnected")
        return {"engine": request.app.state.reasoning.engine}
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", key):
        raise HTTPException(422, "That does not look like a Gemini API key.")
    primary = GeminiRestReasoning(key)
    try:
        accepted = await gemini_accepts(primary)
    except httpx.HTTPError:
        raise HTTPException(502, "Could not reach Google to check the key. Try again.") from None
    if not accepted:
        raise HTTPException(422, "Google rejected this key. Check it in Google AI Studio.")
    request.app.state.reasoning = FallbackReasoning(primary, MockReasoning())
    log.info("gemini_connected")
    return {"engine": primary.engine}
