"""Reports: disk capacity and its forecast, growth, showback per project, and request turnaround. Each is
also a CSV file."""

import csv
import io
from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel

from esm import i18n
from esm.api.deps import DbSession, ViewerUser
from esm.api.routers.fleet import RangeName
from esm.reports.capacity import WATERMARK, capacity, family_growth
from esm.reports.usage import request_times, showback
from esm.telemetry.reader import time_window
from esm.telemetry.store import TelemetryStore

router = APIRouter(prefix="/api/reports", tags=["reports"])


class CapacityOut(BaseModel):
    configured: bool  # the telemetry store, behind the trend
    watermark: float
    clusters: list[dict[str, Any]]


class GrowthOut(BaseModel):
    configured: bool
    rows: list[dict[str, Any]]


class ShowbackOut(BaseModel):
    audit: bool  # request counts come from the audit logs
    projects: list[dict[str, Any]]


class RequestTimesOut(BaseModel):
    stages: dict[str, dict[str, Any]]
    waiting: list[dict[str, Any]]
    requests: list[dict[str, Any]]


async def _store(request: Request, db: DbSession) -> TelemetryStore | None:
    store: TelemetryStore | None = await request.app.state.telemetry.store(db)
    return store


def _cell(value: Any) -> Any:
    """Spreadsheets run cells that start with = + - @: keep such text as text."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value)
    if isinstance(value, str):
        value = i18n.plain(value)  # no invisible direction marks in a file other programs read
        if value[:1] in ("=", "+", "-", "@"):
            return "'" + value
    return value


def csv_file(name: str, columns: list[str], rows: Iterable[dict[str, Any]]) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(c)) for c in columns])
    return Response(
        buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


async def _capacity(request: Request, db: DbSession, range_name: str) -> CapacityOut:
    store = await _store(request, db)
    start, end = time_window(range_name)
    rows = await capacity(db, store, start, end)
    return CapacityOut(configured=store is not None, watermark=WATERMARK, clusters=[asdict(r) for r in rows])


@router.get("/capacity")
async def capacity_report(
    request: Request, db: DbSession, _: ViewerUser, range: RangeName = "30d"
) -> CapacityOut:
    return await _capacity(request, db, range)


@router.get("/capacity.csv")
async def capacity_csv(request: Request, db: DbSession, _: ViewerUser, range: RangeName = "30d") -> Response:
    out = await _capacity(request, db, range)
    columns = [
        "cluster",
        "environment",
        "data_nodes",
        "disk_total",
        "disk_used",
        "fullest_node_pct",
        "store_bytes",
        "growth_per_day",
        "history_days",
        "days_to_watermark",
    ]
    return csv_file("capacity", columns, out.clusters)


async def _growth(request: Request, db: DbSession, range_name: str, cluster_id: int | None) -> GrowthOut:
    store = await _store(request, db)
    if store is None:
        return GrowthOut(configured=False, rows=[])
    start, end = time_window(range_name)
    return GrowthOut(configured=True, rows=await family_growth(db, store, start, end, cluster_id))


@router.get("/growth")
async def growth_report(
    request: Request, db: DbSession, _: ViewerUser, range: RangeName = "7d", cluster_id: int | None = None
) -> GrowthOut:
    return await _growth(request, db, range, cluster_id)


@router.get("/growth.csv")
async def growth_csv(
    request: Request, db: DbSession, _: ViewerUser, range: RangeName = "7d", cluster_id: int | None = None
) -> Response:
    out = await _growth(request, db, range, cluster_id)
    columns = ["cluster", "name", "project", "first_bytes", "last_bytes", "growth_bytes", "per_day", "days"]
    return csv_file("growth", columns, out.rows)


async def _showback(request: Request, db: DbSession, range_name: str) -> ShowbackOut:
    store = await _store(request, db)
    start, end = time_window(range_name)
    rows = await showback(db, store, start, end)
    return ShowbackOut(audit=store is not None, projects=[asdict(r) for r in rows])


@router.get("/showback")
async def showback_report(
    request: Request, db: DbSession, _: ViewerUser, range: RangeName = "30d"
) -> ShowbackOut:
    return await _showback(request, db, range)


@router.get("/showback.csv")
async def showback_csv(request: Request, db: DbSession, _: ViewerUser, range: RangeName = "30d") -> Response:
    out = await _showback(request, db, range)
    columns = [
        "project",
        "name",
        "patterns",
        "indices",
        "shards",
        "docs",
        "store_bytes",
        "primary_bytes",
        "share",
        "indexing_rate",
        "search_rate",
        "requests",
        "clusters",
    ]
    return csv_file("showback", columns, out.projects)


@router.get("/requests")
async def requests_report(db: DbSession, _: ViewerUser) -> RequestTimesOut:
    return RequestTimesOut(**await request_times(db))


@router.get("/requests.csv")
async def requests_csv(db: DbSession, _: ViewerUser) -> Response:
    data = await request_times(db)
    columns = [
        "number",
        "title",
        "status",
        "submitted_at",
        "to_review_hours",
        "to_decision_hours",
        "to_setup_hours",
        "waiting_hours",
        "decided_by",
    ]
    return csv_file("requests", columns, data["requests"])
