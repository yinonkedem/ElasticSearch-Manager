"""Response and request models shared by several routers."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str | None
    email: str | None
    source: str
    roles: list[str]


class UserAdminOut(UserOut):
    disabled: bool
    created_at: datetime
    last_login_at: datetime | None


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str


class EnvironmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    is_production: bool
    sort_order: int


class SystemInfo(BaseModel):
    version: str
    schema_revision: str | None
