from fastapi import APIRouter, Request

from esm import __version__
from esm.api.deps import AnyUser, AppSettings, DbSession
from esm.api.schemas import PortalIdentity, SystemInfo
from esm.auth import directory_config
from esm.portal import banner_color, display_name, portal_id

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
