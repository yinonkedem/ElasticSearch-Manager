"""On-demand analysis of the disk space each field of an index takes (_disk_usage).

Elasticsearch reads the whole index to answer, so an admin starts it from the portal, one cluster at a
time; it runs in the background of the API and the result is kept as a report.
"""

import asyncio
import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.clusters import cluster_connection, secret_box
from esm.config import Settings
from esm.db.models import Cluster, DiskUsageReport
from esm.es import api
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import t

log = structlog.get_logger("esm.disk_usage")

TIMEOUT_SECONDS = 900.0
# A report still "running" after this long was interrupted (the API restarted).
STALE_AFTER = timedelta(minutes=30)
PARTS = ("stored_fields", "doc_values", "points", "norms", "term_vectors", "knn_vectors")


def _sizes(stats: dict[str, Any]) -> dict[str, int]:
    out = {
        "total": int(stats.get("total_in_bytes") or 0),
        "inverted_index": int((stats.get("inverted_index") or {}).get("total_in_bytes") or 0),
    }
    for part in PARTS:
        out[part] = int(stats.get(f"{part}_in_bytes") or 0)
    return out


def summarize(raw: dict[str, Any], index: str) -> dict[str, Any]:
    """Bytes per field and per data structure, from the _disk_usage answer."""
    body = raw.get(index) or next((v for k, v in raw.items() if k != "_shards" and isinstance(v, dict)), {})
    return {
        "store_bytes": int(body.get("store_size_in_bytes") or 0),
        "all_fields": _sizes(body.get("all_fields") or {}),
        "fields": {path: _sizes(stats) for path, stats in (body.get("fields") or {}).items()},
    }


def describe(exc: BaseException) -> str:
    if isinstance(exc, ESError):
        if exc.status == 403:
            return t(
                "The cluster's account may not analyze disk usage: add the role esm_disk_usage (es-setup).",
            )
        return f"{exc.status} {exc.error_type}: {exc.reason}"[:1000]
    if isinstance(exc, TimeoutError):
        return t("No answer within {value} minutes.", value=int(TIMEOUT_SECONDS / 60))
    return (str(exc) or type(exc).__name__)[:1000]


async def run(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, report_id: int) -> None:
    """Analyze the report's index and store the result; the report never stays "running"."""
    async with sessionmaker() as db:
        report = await db.get(DiskUsageReport, report_id)
        cluster = await db.get(Cluster, report.cluster_id) if report else None
        if report is None or cluster is None:
            return
        index = report.index_name
        conn = dataclasses.replace(
            cluster_connection(cluster, secret_box(settings)), read_timeout=TIMEOUT_SECONDS
        )
    result: dict[str, Any] | None = None
    error: str | None = None
    try:
        async with ESClient(conn, ca_bundle=settings.ca_bundle) as es:
            result = summarize(await api.disk_usage(es, index), index)
    except asyncio.CancelledError:
        error = t("Interrupted: the portal stopped before the analysis finished.")
        await _finish(sessionmaker, report_id, None, error)
        raise
    except (ESError, ESUnavailable, TimeoutError) as exc:
        error = describe(exc)
    except Exception as exc:  # the report must not stay "running"
        log.exception("disk_usage.failed", report_id=report_id)
        error = describe(exc)
    await _finish(sessionmaker, report_id, result, error)
    log.info("disk_usage.done", report_id=report_id, index=index, ok=error is None)


async def _finish(
    sessionmaker: async_sessionmaker[AsyncSession],
    report_id: int,
    result: dict[str, Any] | None,
    error: str | None,
) -> None:
    async with sessionmaker() as db:
        report = await db.get(DiskUsageReport, report_id)
        if report is None:
            return
        report.status = "failed" if error else "done"
        report.result = result
        report.error = error
        report.finished_at = datetime.now(UTC)
        await db.commit()


def status_of(report: DiskUsageReport, now: datetime | None = None) -> tuple[str, str | None]:
    """The status to show: a report left running too long was interrupted."""
    now = now or datetime.now(UTC)
    if report.status == "running" and report.requested_at < now - STALE_AFTER:
        return "failed", t("Interrupted: the portal restarted before the analysis finished.")
    return report.status, report.error
