"""This portal's identity: the environment it serves, and a stable id for linking portals later."""

import re
import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from esm.config import Settings
from esm.db.models import AppSetting, Environment

PORTAL_ID = "portal_id"
DEFAULT_COLOR = "#52514e"
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def display_name(settings: Settings) -> str | None:
    """Shown on every page: the configured name, else the environment's short name in capitals."""
    if settings.portal_name:
        return settings.portal_name
    return settings.portal_environment.upper() if settings.portal_environment else None


def banner_color(settings: Settings) -> str:
    color = settings.portal_color or ""
    return color if COLOR.fullmatch(color) else DEFAULT_COLOR


async def portal_id(db: AsyncSession) -> str | None:
    row = await db.get(AppSetting, PORTAL_ID)
    return str(row.value["id"]) if row else None


async def ensure_identity(db: AsyncSession, settings: Settings) -> str:
    """Create this portal's id once, and its environment if it does not exist yet. Returns the id."""
    await db.execute(
        insert(AppSetting).values(key=PORTAL_ID, value={"id": str(uuid.uuid4())}).on_conflict_do_nothing()
    )
    if slug := settings.portal_environment:
        # Several pods run `esm migrate` at once on install: whichever comes first creates the environment.
        await db.execute(
            insert(Environment)
            .values(slug=slug, name=settings.portal_name or slug.title(), sort_order=5)
            .on_conflict_do_nothing(index_elements=[Environment.slug])
        )
    found = await portal_id(db)
    assert found is not None
    return found
