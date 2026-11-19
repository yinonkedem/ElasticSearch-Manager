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
    language: str | None = None  # None: the browser's language
    theme: str | None = None  # None: the computer's light or dark mode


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


class PortalIdentity(BaseModel):
    """Which environment this portal serves: each isolated network has its own portal."""

    name: str | None
    environment: str | None
    color: str
    directory_sign_in: bool = False  # accounts of the organization's directory (AD) can sign in


class SystemInfo(BaseModel):
    version: str
    schema_revision: str | None
    portal_id: str | None = None  # stable id of this installation, for linking portals later
