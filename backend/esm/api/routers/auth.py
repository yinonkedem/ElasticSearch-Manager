from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from esm.api.deps import AppSettings, CurrentSession, DbSession, client_ip
from esm.api.schemas import SessionOut, UserOut
from esm.auth.accounts import normalize_username
from esm.auth.passwords import hash_password, needs_rehash, verify_password
from esm.auth.sessions import (
    SESSION_COOKIE,
    create_session,
    delete_session,
    recent_login_failures,
)
from esm.db.models import User
from esm.portal_audit import record

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response, db: DbSession, settings: AppSettings
) -> SessionOut:
    username = normalize_username(body.username)
    ip = client_ip(request)

    window = timedelta(minutes=settings.login_lockout_minutes)
    if await recent_login_failures(db, username, window) >= settings.login_max_failures:
        record(db, "auth.login_blocked", username=username, ip=ip)
        await db.commit()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many failed sign-in attempts. Try again in {settings.login_lockout_minutes} minutes.",
        )

    user = await db.scalar(select(User).where(User.username == username))
    password_ok = verify_password(user.password_hash if user else None, body.password)
    if user is None or not password_ok or user.disabled or user.source != "local":
        reason = "disabled" if user is not None and user.disabled and password_ok else "invalid_credentials"
        record(db, "auth.login_failed", username=username, ip=ip, details={"reason": reason})
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")

    assert user.password_hash is not None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = datetime.now(UTC)
    token, session = await create_session(
        db,
        user,
        ttl=timedelta(hours=settings.session_ttl_hours),
        ip=ip,
        user_agent=request.headers.get("user-agent"),
    )
    record(db, "auth.login", user=user, ip=ip)
    await db.commit()

    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )
    return SessionOut(user=UserOut.model_validate(user), csrf_token=session.csrf_token)


@router.get("/me")
async def me(session: CurrentSession) -> SessionOut:
    return SessionOut(user=UserOut.model_validate(session.user), csrf_token=session.csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, session: CurrentSession, db: DbSession) -> None:
    await delete_session(db, request.cookies.get(SESSION_COOKIE))
    record(db, "auth.logout", user=session.user, ip=client_ip(request))
    await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
