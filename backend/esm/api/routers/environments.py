from fastapi import APIRouter
from sqlalchemy import select

from esm.api.deps import AnyUser, DbSession
from esm.api.schemas import EnvironmentOut
from esm.db.models import Environment

router = APIRouter(prefix="/api/environments", tags=["inventory"])


@router.get("")
async def list_environments(db: DbSession, _: AnyUser) -> list[EnvironmentOut]:
    rows = await db.scalars(select(Environment).order_by(Environment.sort_order, Environment.name))
    return [EnvironmentOut.model_validate(e) for e in rows]
