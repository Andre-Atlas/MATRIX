"""User authentication API (contract G0 section 1): login, logout, me, password, sessions, and the two ways not to
type the password every time (ADR-025): a session kept for longer and Touch ID keys.

Bodies are validated by hand so a 422 never echoes the input (it may carry a password).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server import audit, device_keys, users
from matrix_server.auth import (
    UserContext,
    client_address,
    client_ip,
    require_user,
    session_absolute_ttl,
    session_idle_ttl,
    session_remember_ttls,
)
from matrix_server.storage.db import as_utc, get_db, utcnow
from matrix_server.storage.models import DeviceKey, Membership, Project, User, WebSession

logger = logging.getLogger("matrix_server.auth")

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[UserContext, Depends(require_user())]

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

LOGIN_FAILED = "invalid email or password"


def parse_body(model: type[BaseModel], payload: Any) -> Any:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False, include_context=False, include_url=False)
        ) from exc


def iso(value: Any) -> str | None:
    value = as_utc(value)
    return value.isoformat().replace("+00:00", "Z") if value is not None else None


def user_out(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "created_at": iso(user.created_at),
        "last_login_at": iso(user.last_login_at),
    }


def memberships_out(db: Session, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Project.id, Project.name, Membership.role)
        .join(Membership, Membership.project_id == Project.id)
        .where(Membership.user_id == user_id)
        .order_by(Project.name, Project.id)
    ).all()
    return [{"project": {"id": pid, "name": name}, "role": role} for pid, name, role in rows]


def request_detail(request: Request) -> dict[str, Any]:
    return {"ip": client_ip(request), "user_agent": (request.headers.get("user-agent") or "")[:300] or None}


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    email: str = Field(min_length=1, max_length=1024)
    password: str = Field(min_length=1, max_length=4096)
    remember: bool = False


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=4096)
    new_password: str = Field(min_length=1, max_length=4096)


class RememberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remember: bool
    current_password: str | None = Field(default=None, min_length=1, max_length=4096)


class DeviceKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=100)
    public_key: str = Field(min_length=1, max_length=200)
    signature: str = Field(min_length=1, max_length=200)


class DeviceLoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key_id: str = Field(min_length=1, max_length=64)
    challenge: str = Field(min_length=1, max_length=200)
    signature: str = Field(min_length=1, max_length=200)


def hasher_busy() -> HTTPException:
    return HTTPException(status_code=503, detail="server busy, retry shortly", headers={"Retry-After": "1"})


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429, detail="too many failed attempts, try again later",
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/login")
def login(request: Request, db: DbSession, payload: Annotated[Any, Body()] = None) -> dict[str, Any]:
    body: LoginIn = parse_body(LoginIn, payload)
    email = users.normalize_email(body.email)
    ip, ip_lock = client_address(request)
    undo: users.Undo = {}
    # Count the attempt before verifying (rows locked, committed before argon2): a parallel burst
    # runs at most PAIR_MAX_FAILURES verifications. Locks refuse without verifying. The per-IP key
    # only applies to a real client address (not the address of a proxy shared by every client).
    retry_after = users.reserve_login_attempt(db, email, ip, ip_lock=ip_lock, undo=undo)
    db.commit()
    if retry_after is not None:
        raise _too_many(retry_after)

    user = users.get_user_by_email(db, email)
    # Always exactly one argon2 verification (dummy hash for unknown users), so both paths cost
    # the same; over-long passwords are verified too and then rejected.
    try:
        ok = users.verify_password(user.password_hash if user else None, body.password)
    except users.PasswordHasherBusy:
        users.release_login_attempt(db, email, ip, ip_lock=ip_lock, undo=undo)
        db.commit()
        raise hasher_busy() from None
    ok = ok and len(body.password) <= users.PASSWORD_MAX_CHARS
    if not ok or user is None:
        locked = users.locked_for_any(db, users.throttle_keys(email, ip, ip_lock)) is not None
        audit.record(
            db,
            action="auth.login_failed",
            actor_kind="user",
            actor_id=user.id if user else None,
            target=user.id if user else None,
            detail={"email": users.mask_email(email), **request_detail(request), "locked": locked},
        )
        db.commit()
        try:  # bounded clean-up of expired throttle rows; never fails the request
            users.purge_stale_login_rows(db)
            db.commit()
        except Exception:
            db.rollback()
            logger.warning("login throttle purge failed", exc_info=True)
        logger.info("login failed for %s from %s", users.mask_email(email), ip)
        raise HTTPException(status_code=401, detail=LOGIN_FAILED, headers={"WWW-Authenticate": "Bearer"})

    users.login_succeeded(db, email, ip, ip_lock=ip_lock, undo=undo)
    try:
        users.rehash_if_needed(user, body.password)
    except users.PasswordHasherBusy:
        pass  # upgrade on a later login
    return _open_session(request, db, user, remember=body.remember)


def _open_session(
    request: Request, db: Session, user: User, *, remember: bool = False, device_key: DeviceKey | None = None
) -> dict[str, Any]:
    """The answer of a login that passed: a new session, its audit row and the token (shown only here)."""
    user.last_login_at = utcnow()
    idle_ttl, absolute_ttl = session_remember_ttls(request) if remember else (None, session_absolute_ttl(request))
    token, web_session = users.create_session(
        db,
        user,
        absolute_ttl=absolute_ttl,
        user_agent=request.headers.get("user-agent"),
        ip=client_ip(request),
        idle_ttl=idle_ttl,
        device_key_id=device_key.id if device_key is not None else None,
    )
    detail = request_detail(request)
    if remember:
        detail["remember"] = True
    if device_key is not None:
        detail |= {"method": "touch_id", "device_key": device_key.id}
    audit.record(db, action="auth.login", actor_kind="user", actor_id=user.id, target=user.id, detail=detail)
    out = {
        "token": token,
        "expires_at": iso(web_session.expires_at),
        "user": user_out(user),
        "memberships": memberships_out(db, user.id),
    }
    db.commit()
    logger.info("login ok for user %s", user.id)
    return out


@router.post("/logout", status_code=204)
def logout(request: Request, db: DbSession, ctx: CurrentUser) -> Response:
    row = db.get(WebSession, ctx.session_id)
    if row is not None and row.revoked_at is None:
        row.revoked_at = utcnow()
    audit.record(
        db, action="auth.logout", actor_kind="user", actor_id=ctx.user.id, target=ctx.user.id,
        detail=request_detail(request),
    )
    return Response(status_code=204)


@router.get("/me")
def me(db: DbSession, ctx: CurrentUser) -> dict[str, Any]:
    return {"user": user_out(ctx.user), "memberships": memberships_out(db, ctx.user.id)}


def _confirm_password(request: Request, db: Session, ctx: UserContext, password: str, failed_action: str) -> User:
    """The user, once the current password is confirmed: counted by the login throttle, 403 and audited when wrong."""
    user = db.get(User, ctx.user.id)
    if user is None:
        raise HTTPException(status_code=401, detail="invalid or missing credentials")
    ip, ip_lock = client_address(request)
    undo: users.Undo = {}
    email = user.email
    retry_after = users.reserve_login_attempt(db, email, ip, ip_lock=ip_lock, undo=undo)
    db.commit()
    if retry_after is not None:
        raise _too_many(retry_after)
    try:
        current_ok = users.verify_password(user.password_hash, password)
    except users.PasswordHasherBusy:
        users.release_login_attempt(db, email, ip, ip_lock=ip_lock, undo=undo)
        db.commit()
        raise hasher_busy() from None
    if not current_ok:
        audit.record(
            db, action=failed_action, actor_kind="user", actor_id=user.id, target=user.id,
            detail=request_detail(request),
        )
        db.commit()
        raise HTTPException(status_code=403, detail="current password is incorrect")
    users.login_succeeded(db, email, ip, ip_lock=ip_lock, undo=undo)  # the current password was right: take the count back
    db.commit()
    return user


@router.post("/password", status_code=204)
def change_password(
    request: Request, db: DbSession, ctx: CurrentUser, payload: Annotated[Any, Body()] = None
) -> Response:
    body: PasswordIn = parse_body(PasswordIn, payload)
    user = _confirm_password(request, db, ctx, body.current_password, "auth.password_change_failed")
    try:
        users.set_password(db, user, body.new_password)
    except users.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except users.PasswordHasherBusy:
        raise hasher_busy() from None
    revoked = users.revoke_user_sessions(db, user.id, except_id=ctx.session_id)
    # Same rule for the Touch ID keys: whoever knew the old password may have added one.
    own = db.get(WebSession, ctx.session_id)
    removed = device_keys.remove_all(db, user.id, except_id=own.device_key_id if own is not None else None)
    audit.record(
        db, action="auth.password_change", actor_kind="user", actor_id=user.id, target=user.id,
        detail={**request_detail(request), "revoked_sessions": revoked, "removed_device_keys": removed},
    )
    return Response(status_code=204)


@router.post("/remember")
def set_remember(
    request: Request, db: DbSession, ctx: CurrentUser, payload: Annotated[Any, Body()] = None
) -> dict[str, Any]:
    """Keep the current session for longer, or go back to the normal limits. Keeping it asks for the password: a
    borrowed or stolen session must not be able to extend itself."""
    body: RememberIn = parse_body(RememberIn, payload)
    now = utcnow()
    if body.remember:
        if body.current_password is None:
            raise HTTPException(status_code=422, detail="current_password is required")
        _confirm_password(request, db, ctx, body.current_password, "auth.remember_failed")
    row = db.get(WebSession, ctx.session_id)
    if row is None or row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="invalid or missing credentials")
    if body.remember:
        idle_ttl, absolute_ttl = session_remember_ttls(request)
        row.idle_ttl_seconds = int(idle_ttl.total_seconds())
        row.expires_at = now + absolute_ttl
    else:
        row.idle_ttl_seconds = None
        row.expires_at = min(as_utc(row.expires_at), now + session_absolute_ttl(request))
    audit.record(
        db, action="auth.remember", actor_kind="user", actor_id=ctx.user.id, target=ctx.user.id,
        detail={**request_detail(request), "remember": body.remember},
    )
    return {"remember": body.remember, "expires_at": iso(row.expires_at)}


def _session_out(row: WebSession, current_id: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "created_at": iso(row.created_at),
        "last_seen_at": iso(row.last_seen_at),
        "expires_at": iso(row.expires_at),
        "user_agent": row.user_agent,
        "ip": row.ip,
        "current": row.id == current_id,
        "remember": row.idle_ttl_seconds is not None,
        "touch_id": row.device_key_id is not None,
    }


@router.get("/sessions")
def list_sessions(request: Request, db: DbSession, ctx: CurrentUser) -> dict[str, Any]:
    rows = users.active_sessions(db, ctx.user.id, session_idle_ttl(request))
    return {"items": [_session_out(r, ctx.session_id) for r in rows]}


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: str, request: Request, db: DbSession, ctx: CurrentUser) -> Response:
    row = db.get(WebSession, session_id) if len(session_id) == 64 else None
    if row is None or row.user_id != ctx.user.id or row.revoked_at is not None:
        raise HTTPException(status_code=404, detail="session not found")
    row.revoked_at = utcnow()
    audit.record(
        db, action="auth.session_revoke", actor_kind="user", actor_id=ctx.user.id, target=ctx.user.id,
        detail=request_detail(request),
    )
    return Response(status_code=204)


# --- Touch ID keys (ADR-025) ---------------------------------------------------------------------


def _device_key_out(row: DeviceKey) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "created_at": iso(row.created_at), "last_used_at": iso(row.last_used_at)}


@router.get("/device-keys")
def list_device_keys(db: DbSession, ctx: CurrentUser) -> dict[str, Any]:
    return {"items": [_device_key_out(k) for k in device_keys.keys_of(db, ctx.user.id)]}


@router.post("/device-keys", status_code=201)
def add_device_key(
    request: Request, db: DbSession, ctx: CurrentUser, payload: Annotated[Any, Body()] = None
) -> dict[str, Any]:
    """Register the public half of a key. Asks for the password (a new way in) and for a signature of the key over
    itself, which proves that the Mac holds the private half. The current session becomes the key's."""
    body: DeviceKeyIn = parse_body(DeviceKeyIn, payload)
    user = _confirm_password(request, db, ctx, body.current_password, "auth.device_key_add_failed")
    try:
        row = device_keys.add(db, user, body.name, body.public_key, body.signature)
    except device_keys.DeviceKeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    web_session = db.get(WebSession, ctx.session_id)
    if web_session is not None:
        web_session.device_key_id = row.id
    audit.record(
        db, action="auth.device_key_add", actor_kind="user", actor_id=user.id, target=row.id,
        detail={**request_detail(request), "name": row.name},
    )
    return _device_key_out(row)


@router.delete("/device-keys/{key_id}", status_code=204)
def remove_device_key(key_id: str, request: Request, db: DbSession, ctx: CurrentUser) -> Response:
    """Remove a key and sign out the sessions it opened, except the one asking."""
    row = db.get(DeviceKey, key_id) if len(key_id) <= 32 else None
    if row is None or row.user_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="device key not found")
    device_keys.remove(db, row, except_session=ctx.session_id)
    audit.record(
        db, action="auth.device_key_remove", actor_kind="user", actor_id=ctx.user.id, target=key_id,
        detail=request_detail(request),
    )
    return Response(status_code=204)


@router.post("/device-keys/{key_id}/challenge")
def device_challenge(key_id: str, db: DbSession) -> dict[str, Any]:
    """Public: the text the key must sign to log in. 404 tells the app that its key was removed; the ids are random, so
    asking says nothing about accounts."""
    challenge = device_keys.new_challenge(db, key_id) if len(key_id) <= 32 else None
    if challenge is None:
        raise HTTPException(status_code=404, detail="device key not found")
    return {"challenge": challenge, "expires_in": int(device_keys.CHALLENGE_TTL.total_seconds())}


@router.post("/device-login")
def device_login(request: Request, db: DbSession, payload: Annotated[Any, Body()] = None) -> dict[str, Any]:
    """Log in with a key instead of the password. Same answer as `/login`."""
    body: DeviceLoginIn = parse_body(DeviceLoginIn, payload)
    # The challenge is spent before the signature is looked at, so each one buys a single guess.
    row = device_keys.take_challenge(db, body.key_id, body.challenge)
    db.commit()
    if row is None or not device_keys.verify_login(row, body.challenge, body.signature):
        if row is not None:
            audit.record(
                db, action="auth.login_failed", actor_kind="user", actor_id=row.user_id, target=row.user_id,
                detail={**request_detail(request), "method": "touch_id", "device_key": row.id},
            )
            db.commit()
        raise HTTPException(status_code=401, detail="device login failed", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="device login failed", headers={"WWW-Authenticate": "Bearer"})
    row.last_used_at = utcnow()
    device_keys.revoke_sessions(db, row.id)  # the app keeps one session per key: the one it closed is over
    return _open_session(request, db, user, device_key=row)
