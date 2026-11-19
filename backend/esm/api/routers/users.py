from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.api.schemas import UserAdminOut
from esm.auth.accounts import normalize_username, revoke_sessions
from esm.auth.passwords import hash_password, password_problem
from esm.auth.rbac import ADMIN
from esm.db.models import User
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/admin/users", tags=["admin"])

Role = Literal["admin", "viewer", "developer"]


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9._@-]{2,128}$")
    display_name: str | None = Field(default=None, max_length=256)
    email: str | None = Field(default=None, max_length=256)
    password: str = Field(max_length=1024)
    roles: list[Role] = Field(min_length=1)


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=256)
    email: str | None = Field(default=None, max_length=256)
    roles: list[Role] | None = Field(default=None, min_length=1)
    disabled: bool | None = None
    password: str | None = Field(default=None, max_length=1024)


@router.get("")
async def list_users(db: DbSession, _: AdminUser) -> list[UserAdminOut]:
    users = await db.scalars(select(User).order_by(User.username))
    return [UserAdminOut.model_validate(u) for u in users]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> UserAdminOut:
    if problem := password_problem(body.password, settings.password_min_length):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    username = normalize_username(body.username)
    if await db.scalar(select(User.id).where(User.username == username)):
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("User '{username}' already exists", username=username)
        )
    user = User(
        username=username,
        display_name=body.display_name,
        email=body.email,
        password_hash=hash_password(body.password),
        roles=[str(role) for role in sorted(set(body.roles))],
    )
    db.add(user)
    await db.flush()
    record(
        db,
        "user.create",
        user=admin,
        target_type="user",
        target_id=user.id,
        details={"username": username, "roles": user.roles},
        ip=client_ip(request),
    )
    await db.commit()
    return UserAdminOut.model_validate(user)


@router.patch("/{user_id}")
async def update_user(
    user_id: int, body: UserUpdate, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> UserAdminOut:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("User not found"))
    if user.id == admin.id and (body.disabled or (body.roles is not None and ADMIN not in body.roles)):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, t("You cannot disable yourself or remove your own admin role")
        )

    changed: dict[str, object] = {}
    if body.display_name is not None:
        user.display_name = changed["display_name"] = body.display_name
    if body.email is not None:
        user.email = changed["email"] = body.email
    if body.roles is not None:
        roles: list[str] = sorted(set(body.roles))
        user.roles = changed["roles"] = roles
    if body.disabled is not None:
        user.disabled = changed["disabled"] = body.disabled
    if body.password is not None:
        if problem := password_problem(body.password, settings.password_min_length):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        user.password_hash = hash_password(body.password)
        changed["password"] = "reset"  # noqa: S105 - audit marker, not a password
    if body.disabled or body.password is not None:
        await revoke_sessions(db, user.id)

    record(
        db,
        "user.update",
        user=admin,
        target_type="user",
        target_id=user.id,
        details=changed,
        ip=client_ip(request),
    )
    await db.commit()
    return UserAdminOut.model_validate(user)
