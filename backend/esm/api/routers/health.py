from typing import Any

from fastapi import APIRouter, Request, Response, status

from esm.db.migrate import current_revision

router = APIRouter(tags=["health"])


@router.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    """Liveness: the process is up. Does not touch the database."""
    return {"status": "ok"}


@router.get("/readyz", include_in_schema=False)
async def readyz(request: Request, response: Response) -> dict[str, Any]:
    """Readiness: the database answers and its schema matches this version of the code."""
    expected = request.app.state.schema_head
    try:
        async with request.app.state.engine.connect() as conn:
            current = await current_revision(conn)
    except Exception as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "unreachable", "error": type(exc).__name__}
    if current != expected:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "ok", "schema": current, "expected_schema": expected}
    return {"status": "ok", "schema": current}
