"""Where the directory settings live: app_settings, with the service account's password encrypted."""

from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from esm.auth.directory import DirectorySettings
from esm.db.models import AppSetting

KEY = "directory"


async def load(db: AsyncSession) -> tuple[DirectorySettings, str | None]:
    """The settings, and the encrypted service account password (None if not set)."""
    row = await db.get(AppSetting, KEY)
    if row is None:
        return DirectorySettings(), None
    value: dict[str, Any] = dict(row.value)
    encrypted = value.pop("bind_password_enc", None)
    return DirectorySettings.model_validate(value), encrypted


async def save(db: AsyncSession, settings: DirectorySettings, password_enc: str | None) -> None:
    value = {**settings.model_dump(), "bind_password_enc": password_enc}
    statement = insert(AppSetting).values(key=KEY, value=value)
    await db.execute(statement.on_conflict_do_update(index_elements=[AppSetting.key], set_={"value": value}))
