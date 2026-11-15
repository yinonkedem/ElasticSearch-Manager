from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.auth.passwords import hash_password
from esm.auth.rbac import ADMIN
from esm.db.models import User, UserSession


def normalize_username(username: str) -> str:
    return username.strip().lower()


async def revoke_sessions(db: AsyncSession, user_id: int) -> None:
    await db.execute(delete(UserSession).where(UserSession.user_id == user_id))


async def upsert_admin(db: AsyncSession, username: str, password: str) -> User:
    """Create a local admin, or reset an existing account's password, re-enable it and grant admin.

    Break-glass path for `esm create-admin`; existing sessions of that account are revoked.
    """
    username = normalize_username(username)
    user = await db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, display_name=username, roles=[ADMIN])
        db.add(user)
    else:
        await revoke_sessions(db, user.id)
        if ADMIN not in user.roles:
            user.roles = [*user.roles, ADMIN]
    user.source = "local"
    user.password_hash = hash_password(password)
    user.disabled = False
    return user
