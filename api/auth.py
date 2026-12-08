"""Sign-in, sign-out and admin account management."""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from core.models import LoginInput, NewUser, RoleChange, UserView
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
