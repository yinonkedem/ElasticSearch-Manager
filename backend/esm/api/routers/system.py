from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from esm import __version__
from esm.api.deps import AdminUser, AnyUser, AppSettings, DbSession, client_ip
from esm.api.schemas import PortalIdentity, SystemInfo
from esm.auth import directory_config
from esm.i18n import t
from esm.portal import (
    COLOR,
    MAX_LINKS,
    banner_color,
    display_name,
    load_links,
    portal_address,
    portal_id,
    save_links,
)
from esm.portal_audit import record

router = APIRouter(prefix="/api/system", tags=["system"])
public_router = APIRouter(prefix="/api", tags=["system"])


@public_router.get("/portal")
async def portal(settings: AppSettings, db: DbSession) -> PortalIdentity:
    """Which environment this portal serves. Public: the sign-in page shows it before anyone signs in."""
    config, _ = await directory_config.load(db)
    return PortalIdentity(
        name=display_name(settings),
        environment=settings.portal_environment,
        color=banner_color(settings),
        directory_sign_in=config.enabled and bool(config.urls),
    )


@router.get("/info")
async def system_info(request: Request, db: DbSession, _: AnyUser) -> SystemInfo:
    return SystemInfo(
        version=__version__, schema_revision=request.app.state.schema_head, portal_id=await portal_id(db)
    )


# ------------------------------------------------------------------ the other environments' portals
class PortalLink(BaseModel):
    """Another environment's portal: a link people open in their browser (the portals never connect)."""

    name: str = Field(min_length=1, max_length=40)
    url: str = Field(min_length=1, max_length=300)
    color: str | None = None  # its banner color, "#rrggbb"

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        name = " ".join(value.split())
        if not name:
            raise ValueError(t("Give the portal a name, for example Production"))
        return name

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return portal_address(value)

    @field_validator("color")
    @classmethod
    def _color(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not COLOR.fullmatch(value):
            raise ValueError(t("A color is written #rrggbb, for example #b42318"))
        return value.lower()


class PortalLinksIn(BaseModel):
    links: list[PortalLink] = Field(default_factory=list, max_length=MAX_LINKS)

    @model_validator(mode="after")
    def _once_each(self) -> "PortalLinksIn":
        seen: set[str] = set()
        for link in self.links:
            if link.url.lower() in seen:
                raise ValueError(t("{url} is listed twice", url=link.url))
            seen.add(link.url.lower())
        return self


@router.get("/portal-links")
async def get_portal_links(db: DbSession, _: AnyUser) -> list[PortalLink]:
    """The portals of the other environments, shown at the top of every page. Nothing is sent to them."""
    return [PortalLink.model_construct(**link) for link in await load_links(db)]


@router.put("/portal-links")
async def put_portal_links(
    body: PortalLinksIn, request: Request, db: DbSession, admin: AdminUser
) -> list[PortalLink]:
    links = [link.model_dump() for link in body.links]
    await save_links(db, links, admin.username)
    record(db, "portal.links", user=admin, details={"links": links}, ip=client_ip(request))
    await db.commit()
    return body.links
