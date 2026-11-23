"""This portal's identity: the environment it serves and a stable id; and the addresses of the other
environments' portals. The portals never connect to each other: those addresses are links for the browser."""

import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from esm.config import Settings
from esm.db.models import AppSetting, Environment
from esm.i18n import t
from esm.telemetry.config import load_setting, save_setting

PORTAL_ID = "portal_id"
LINKS = "portal_links"
MAX_LINKS = 12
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


def portal_address(value: str) -> str:
    """Another portal's address as people open it: http(s) and a host, nothing to sign in with, no ? or #."""
    address = value.strip()
    try:
        parts = urlsplit(address)
        port_ok = parts.port is None or parts.port > 0
    except ValueError:
        parts, port_ok = None, False
    if parts is None or not port_ok or parts.scheme.lower() not in ("https", "http") or not parts.hostname:
        raise ValueError(t("A portal's address starts with https:// (or http://) and its host name"))
    if parts.username or parts.password or parts.query or parts.fragment or any(c.isspace() for c in address):
        raise ValueError(t("A portal's address is only its web address: no user name, no ? and no #"))
    return address.rstrip("/")


async def load_links(db: AsyncSession) -> list[dict[str, Any]]:
    """The portals of the other environments, in the order the DBA team listed them."""
    raw = await load_setting(db, LINKS) or {}
    return [
        {"name": link["name"], "url": link["url"], "color": link.get("color")}
        for link in raw.get("links", [])
        if isinstance(link, dict) and isinstance(link.get("name"), str) and isinstance(link.get("url"), str)
    ]


async def save_links(db: AsyncSession, links: list[dict[str, Any]], by: str | None) -> None:
    await save_setting(db, LINKS, {"links": links}, by)
