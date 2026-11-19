"""Shared state while one collected item is applied to the database."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import ChangeEvent, Cluster, ClusterState
from esm.i18n import T, Text, to_json

SEVERITIES = ("info", "warning", "critical")


@dataclass
class IngestContext:
    db: AsyncSession
    cluster: Cluster
    state: ClusterState
    now: datetime
    # (stream, document) pairs written to the telemetry store after the transaction commits.
    telemetry: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    events: int = 0
    # Mappings already stored in this transaction (daily indices of a family usually share one).
    stored_mappings: set[str] = field(default_factory=set)
    # The previous successful run of the job being applied: changes it finds happened after this.
    since: datetime | None = None

    def baseline_done(self, kind: str) -> bool:
        """False on the very first collection of `kind`: that run sets the baseline, without events."""
        return bool((self.state.baselines or {}).get(kind))

    def mark_baseline(self, kind: str) -> None:
        if not self.baseline_done(kind):
            self.state.baselines = {**(self.state.baselines or {}), kind: True}

    def summary(self, section: str, value: dict[str, Any]) -> None:
        self.state.summary = {**(self.state.summary or {}), section: value}

    def event(
        self,
        kind: str,
        object_kind: str,
        object_name: str,
        summary: Text,
        *,
        severity: str = "info",
        details: dict[str, Any] | None = None,
        family_key: str | None = None,
    ) -> None:
        self.events += 1
        self.db.add(
            ChangeEvent(
                ts=self.now,
                cluster_id=self.cluster.id,
                kind=kind,
                object_kind=object_kind,
                object_name=object_name[:400],
                family_key=family_key,
                severity=severity,
                # English in the row; the message renders in each reader's language.
                summary=summary if isinstance(summary, str) else summary.render("en"),
                summary_msg=None if isinstance(summary, str) else to_json(summary),
                details=details or {},
                since=self.since,
            )
        )

    def metric(self, stream: str, document: dict[str, Any]) -> None:
        doc = {
            "@timestamp": self.now.isoformat(),
            "cluster": {"id": str(self.cluster.id), "slug": self.cluster.slug},
            "env": self.cluster.environment.slug,
            **document,
        }
        self.telemetry.append((stream, doc))

    def mark_reachable(self) -> None:
        cluster = self.cluster
        if cluster.status in ("unreachable", "auth_failed", "error") and self.baseline_done("health"):
            self.event(
                "cluster.recovered",
                "cluster",
                cluster.slug,
                T("{cluster} is reachable again", cluster=cluster.name),
            )
        cluster.status = "ok"
        cluster.status_message = None
        cluster.last_seen_at = self.now


def from_millis(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, UTC) if value not in (None, "", "-") else None
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "", "-") else None
    except (TypeError, ValueError):
        return None
