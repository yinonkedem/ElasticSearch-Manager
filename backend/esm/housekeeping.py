"""Daily cleanup so the database stays small: expired sessions, and history past its retention."""

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.config import Settings
from esm.db.models import (
    AdvisorFinding,
    AutomationRun,
    ChangeEvent,
    DiskUsageReport,
    EsDataStream,
    EsFamily,
    EsIndex,
    EsObject,
    FamilyMappingVersion,
    GuideImage,
    MappingBlob,
    PortalAudit,
    UserSession,
)

log = structlog.get_logger("esm.housekeeping")
UNSAVED_PICTURE_DAYS = 7  # long enough for a guide written over several days


async def run_housekeeping(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> dict[str, int]:
    """Delete what is past its retention. Returns how many rows each step removed."""
    now = datetime.now(UTC)
    gone_before = now - timedelta(days=settings.deleted_retention_days)
    history_before = now - timedelta(days=settings.events_retention_days)
    removed: dict[str, int] = {}
    async with sessionmaker() as db:
        steps = {
            "expired_sessions": delete(UserSession).where(UserSession.expires_at < now),
            # Things that no longer exist in the clusters (their deletion stays in the change timeline).
            "deleted_indices": delete(EsIndex).where(EsIndex.deleted_at < gone_before),
            "deleted_data_streams": delete(EsDataStream).where(EsDataStream.deleted_at < gone_before),
            "deleted_families": delete(EsFamily).where(EsFamily.deleted_at < gone_before),
            "deleted_objects": delete(EsObject).where(EsObject.deleted_at < gone_before),
            "old_change_events": delete(ChangeEvent).where(ChangeEvent.ts < history_before),
            # Mapping history and disk usage reports are part of the history, kept as long as the timeline.
            "old_mapping_versions": delete(FamilyMappingVersion).where(
                FamilyMappingVersion.last_seen_at < history_before
            ),
            "old_disk_usage_reports": delete(DiskUsageReport).where(
                DiskUsageReport.requested_at < history_before
            ),
            # Resolved findings are history too.
            "old_findings": delete(AdvisorFinding).where(
                AdvisorFinding.status == "resolved", AdvisorFinding.resolved_at < history_before
            ),
            "old_portal_audit": delete(PortalAudit).where(
                PortalAudit.ts < now - timedelta(days=settings.audit_retention_days)
            ),
            # Automation runs are kept as long as the portal's own audit.
            "old_automation_runs": delete(AutomationRun).where(
                AutomationRun.run_at < now - timedelta(days=settings.audit_retention_days)
            ),
            # Pictures uploaded while writing a new guide that was never saved.
            "unsaved_guide_pictures": delete(GuideImage).where(
                GuideImage.guide_id.is_(None),
                GuideImage.created_at < now - timedelta(days=UNSAVED_PICTURE_DAYS),
            ),
        }
        for name, statement in steps.items():
            result = await db.execute(statement)
            removed[name] = int(getattr(result, "rowcount", 0) or 0)
        # Mappings no index uses and no history shows any more (their fields go with them).
        unused = delete(MappingBlob).where(
            MappingBlob.last_stored_at < gone_before,
            ~exists(select(EsIndex.uuid).where(EsIndex.mapping_hash == MappingBlob.hash)),
            ~exists(select(FamilyMappingVersion.hash).where(FamilyMappingVersion.hash == MappingBlob.hash)),
        )
        removed["unused_mappings"] = int(getattr(await db.execute(unused), "rowcount", 0) or 0)
        await db.commit()
    log.info("housekeeping.done", **removed)
    return removed
