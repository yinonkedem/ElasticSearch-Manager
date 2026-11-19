"""FastAPI dependencies: database session, settings, the signed-in user and role checks."""

import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from esm.auth.rbac import ADMIN, DEVELOPER, VIEWER, has_any_role
from esm.auth.sessions import CSRF_HEADER, SESSION_COOKIE, resolve_session
from esm.config import Settings
from esm.db.models import User, UserSession
from esm.i18n import t

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


DbSession = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


async def get_current_session(request: Request, db: DbSession) -> UserSession:
    session = await resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, t("Not signed in"))
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not secrets.compare_digest(sent.encode(), session.csrf_token.encode()):
            raise HTTPException(status.HTTP_403_FORBIDDEN, t("Missing or invalid CSRF token"))
    return session


CurrentSession = Annotated[UserSession, Depends(get_current_session)]


def require_roles(*roles: str) -> Callable[..., Awaitable[User]]:
    """Dependency that returns the signed-in user if they hold one of `roles` (admin always passes)."""

    async def dependency(session: CurrentSession) -> User:
        if not has_any_role(session.user.roles, roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, t("Your role does not allow this action"))
        return session.user

    return dependency


AnyUser = Annotated[User, Depends(require_roles())]
ViewerUser = Annotated[User, Depends(require_roles(VIEWER))]
AdminUser = Annotated[User, Depends(require_roles(ADMIN))]
# Developers and admins: may ask for Elasticsearch resources (viewers only look).
RequesterUser = Annotated[User, Depends(require_roles(DEVELOPER))]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
