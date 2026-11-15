"""Server-side sessions: an opaque cookie token stored hashed in PostgreSQL, plus a per-session CSRF token."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import PortalAudit, User, UserSession

SESSION_COOKIE = "esm_session"
CSRF_HEADER = "X-CSRF-Token"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(
    db: AsyncSession, user: User, *, ttl: timedelta, ip: str | None, user_agent: str | None
) -> tuple[str, UserSession]:
    token = secrets.token_urlsafe(32)
    session = UserSession(
        id=hash_token(token),
        user_id=user.id,
        csrf_token=secrets.token_urlsafe(32),
        expires_at=datetime.now(UTC) + ttl,
        ip=ip,
        user_agent=(user_agent or "")[:512] or None,
    )
    session.user = user
    db.add(session)
    # Housekeeping: drop this user's expired sessions.
    await db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= func.now())
    )
    return token, session


async def resolve_session(db: AsyncSession, token: str | None) -> UserSession | None:
    if not token:
        return None
    session = await db.get(UserSession, hash_token(token))
    if session is None or session.expires_at <= datetime.now(UTC) or session.user.disabled:
        return None
    return session


async def delete_session(db: AsyncSession, token: str | None) -> None:
    if token:
        await db.execute(delete(UserSession).where(UserSession.id == hash_token(token)))


async def recent_login_failures(db: AsyncSession, username: str, window: timedelta) -> int:
    """Failed logins for this username inside the lockout window (counted from the portal audit trail)."""
    since = datetime.now(UTC) - window
    count = await db.scalar(
        select(func.count())
        .select_from(PortalAudit)
        .where(
            PortalAudit.action == "auth.login_failed",
            PortalAudit.username == username,
            PortalAudit.ts >= since,
        )
    )
    return int(count or 0)
