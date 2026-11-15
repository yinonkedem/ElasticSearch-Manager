from fastapi import APIRouter, Request

from esm import __version__
from esm.api.deps import AnyUser
from esm.api.schemas import SystemInfo

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/info")
async def system_info(request: Request, _: AnyUser) -> SystemInfo:
    return SystemInfo(version=__version__, schema_revision=request.app.state.schema_head)
