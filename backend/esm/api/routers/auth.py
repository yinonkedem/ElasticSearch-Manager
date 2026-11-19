import asyncio
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.api.deps import AppSettings, CurrentSession, DbSession, client_ip
from esm.api.schemas import SessionOut, UserOut
from esm.auth import directory, directory_config
from esm.auth.accounts import normalize_username, revoke_sessions
from esm.auth.passwords import hash_password, needs_rehash, verify_password
from esm.auth.sessions import (
    SESSION_COOKIE,
    create_session,
    delete_session,
    recent_login_failures,
)
from esm.clusters import secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import Project, ProjectMember, User
from esm.i18n import t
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
            t(
                "Too many failed sign-in attempts. Try again in {login_lockout_minutes} minutes.",
                login_lockout_minutes=settings.login_lockout_minutes,
            ),
        )

    found = await db.scalar(select(User).where(User.username == username))
    # A local account always signs in locally: an AD account can never take over a local name (break-glass).
    if found is not None and found.source == "local":
        user: User | None = found
        password_ok = verify_password(found.password_hash, body.password)
        reason = "disabled" if found.disabled and password_ok else "invalid_credentials"
        if not password_ok or found.disabled:
            user = None
        elif found.password_hash and needs_rehash(found.password_hash):
            found.password_hash = hash_password(body.password)
    else:
        user, reason = await _directory_sign_in(db, settings, username, body.password, ip)
    if user is None:
        record(db, "auth.login_failed", username=username, ip=ip, details={"reason": reason})
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, t("Wrong username or password"))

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


async def _directory_sign_in(
    db: AsyncSession, settings: Settings, username: str, password: str, ip: str | None
) -> tuple[User | None, str]:
    """Sign in with Active Directory: the portal user (created or brought up to date), or None and why."""
    config, encrypted = await directory_config.load(db)
    if not config.enabled or not config.urls:
        return None, "invalid_credentials"
    try:
        service_password = (
            str(secret_box(settings).decrypt(encrypted).get("password", "")) if encrypted else ""
        )
    except MasterKeyMissing:
        service_password = ""
    connect = directory.connector(config, settings.ca_bundle)
    try:
        account = await asyncio.to_thread(
            directory.authenticate, config, service_password, username, password, connect
        )
    except directory.DirectoryError as exc:
        record(db, "auth.directory_error", username=username, ip=ip, details={"error": str(exc)[:300]})
        await db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            t(
                "The directory (AD) cannot be used right now. Try again later, or sign in with a local "
                "account."
            ),
        ) from exc
    if account is None:
        return None, "invalid_credentials"
    projects = {
        p.id: p.directory_groups
        for p in await db.scalars(select(Project).where(Project.directory_groups != []))
    }
    access = directory.access_for(account.groups, config.role_mappings, projects)
    user = await db.scalar(select(User).where(User.username == account.username))
    if user is not None and user.source == "local":
        return None, "local_account_exists"  # the directory name of this account belongs to a local account
    if user is not None and user.disabled:
        return None, "disabled"
    if not access.roles:
        if user is not None:  # removed from every mapped group in AD: nothing of the old access remains
            user.roles = []
            await db.execute(
                delete(ProjectMember).where(
                    ProjectMember.user_id == user.id, ProjectMember.source == "directory"
                )
            )
            await revoke_sessions(db, user.id)
        record(
            db, "auth.login_denied", username=account.username, ip=ip, details={"reason": "no_mapped_group"}
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            t("Your account is not in an AD group that may use ES Manager. Ask your DBA team for access."),
        )
    if user is None:
        user = User(username=account.username, source="ldap", password_hash=None)
        db.add(user)
    user.roles = access.roles
    user.display_name = account.display_name
    user.email = account.email
    await db.flush()
    # Project memberships from AD groups follow the directory; memberships an admin added stay.
    current = {
        m.project_id: m
        for m in await db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id))
    }
    for project_id in access.project_ids - current.keys():
        db.add(ProjectMember(project_id=project_id, user_id=user.id, role="member", source="directory"))
    for project_id, member in current.items():
        if member.source == "directory" and project_id not in access.project_ids:
            await db.delete(member)
    return user, "ok"


@router.get("/me")
async def me(session: CurrentSession) -> SessionOut:
    return SessionOut(user=UserOut.model_validate(session.user), csrf_token=session.csrf_token)


class PreferencesIn(BaseModel):
    language: Literal["en", "he"] | None = None  # None: follow the browser
    theme: Literal["light", "dark"] | None = None  # None: follow the computer


@router.put("/me/preferences")
async def save_preferences(body: PreferencesIn, session: CurrentSession, db: DbSession) -> UserOut:
    """The signed-in person's language and light or dark mode, remembered in their account."""
    user = session.user
    user.language, user.theme = body.language, body.theme
    await db.commit()
    return UserOut.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, session: CurrentSession, db: DbSession) -> None:
    await delete_session(db, request.cookies.get(SESSION_COOKIE))
    record(db, "auth.logout", user=session.user, ip=client_ip(request))
    await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
