"""The Troubleshooting page: which of its problems the scans found on which cluster, with a fix to run.

Each topic is one article of the page (frontend/src/troubleshooting/articles/<key>.<lang>.md). It names
the advisor rules that recognize the problem: the page runs them now over what the scans stored (as the
advisor does, without asking a cluster anything), with the thresholds set under Advisor → Rules, also for a
rule switched off there. A finding brings the commands of its cluster, and when one built-in automation fixes
it, that automation with its fields filled in: the page opens it for a dry run and an apply with an admin
account.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import i18n
from esm.advisor.engine import COLLECTION_RULE, rule_configs
from esm.advisor.facts import load_cluster
from esm.advisor.rule import RULES, Finding, RuleConfig
from esm.automations import BUILTIN
from esm.db.models import Cluster, ClusterScan
from esm.i18n import t

# Without a scan kind of their own: shown as of the last health check (every 5 minutes, also on demand).
HEALTH = "health"
# Which scan button refreshes what a topic looks at (esm.collect.scheduler.SCANS).
TOPICS: dict[str, tuple[tuple[str, ...], str]] = {
    "node-down": (("nodes.missing",), "nodes"),
    "cluster-red-yellow": (("cluster.health", "cluster.allocation_off"), HEALTH),
    "disk-full": (("resilience.read_only", "resilience.disk"), "indices"),
    "heap-memory": (("resilience.heap",), "nodes"),
    "high-cpu": (("nodes.cpu",), "nodes"),
    "rejected-requests": (("resilience.rejections",), "nodes"),
    "lifecycle-errors": (("lifecycle.error",), "indices"),
    "too-many-fields": (("mapping.field_limit",), "indices"),
    "too-many-shards": (("shards.per_node",), HEALTH),
    "snapshots-failing": (("snapshots.failing",), "objects"),
    "cluster-unreachable": ((COLLECTION_RULE,), HEALTH),
}
log = structlog.get_logger("esm.troubleshooting")
# A rule that reads another scan than its topic's: the scan its finding is as of.
RULE_SCAN = {
    "cluster.allocation_off": "objects",
    "resilience.disk": "nodes",
    "lifecycle.error": "indices",
}
ALL_BUT = ("usage", "audit")  # a scan of everything (no kinds) reads all but these
MAX_NAMES = 50  # indices in one request path


@dataclass
class Apply:
    automation: str
    values: dict[str, str] = field(default_factory=dict)


@dataclass
class Found:
    topic: str
    finding: Finding
    cluster: Cluster
    apply: Apply | None
    server: dict[str, Any] | None
    scan: str  # the scan button that refreshes it ("health": the 5-minute check)
    scanned_at: datetime | None


def _names(names: list[str]) -> str:
    return ",".join(sorted(names)[:MAX_NAMES])


def apply_for(finding: Finding) -> Apply | None:
    """The built-in automation that fixes this finding, with its fields from what the scans found."""
    evidence = finding.evidence or {}
    if finding.rule == "resilience.read_only":
        blocked = [
            name
            for name, blocks in (evidence.get("indices") or {}).items()
            if "read_only_allow_delete" in blocks
        ]
        return Apply("remove-disk-block", {"indices": _names(blocked)}) if blocked else None
    if finding.rule == "cluster.allocation_off":
        return Apply("enable-allocation")
    if finding.rule == "cluster.health":
        failed = "ALLOCATION_FAILED" in (evidence.get("reasons") or [])
        if failed or "retry_failed" in str(evidence.get("explanation") or ""):
            return Apply("retry-failed-shards")
        return None
    if finding.rule == "lifecycle.error":
        return Apply("retry-lifecycle", {"indices": _names(evidence.get("indices") or [])})
    if finding.rule == "snapshots.failing":
        return Apply("run-snapshot-policy", {"policy": finding.object_key.split(":", 1)[-1]})
    if finding.rule == "resilience.heap":
        return Apply("clear-fielddata")
    if finding.rule == "nodes.cpu":
        return Apply("cancel-task")
    return None


def server_for(finding: Finding) -> dict[str, Any] | None:
    """For a node that left: the server to check (its steps are run there by hand: the portal has no SSH)."""
    if finding.rule != "nodes.missing" or finding.object_kind != "node":
        return None
    evidence = finding.evidence or {}
    return {"node": evidence.get("node"), "host": evidence.get("host"), "ip": evidence.get("ip")}


async def _scanned(db: AsyncSession, cluster: Cluster) -> dict[str, datetime]:
    """When each scan kind last finished on this cluster (the health check: when it last answered)."""
    out: dict[str, datetime] = {}
    if cluster.last_seen_at:
        out[HEALTH] = cluster.last_seen_at
    scans = await db.scalars(
        select(ClusterScan)
        .where(ClusterScan.cluster_id == cluster.id, ClusterScan.status == "done")
        .order_by(ClusterScan.finished_at.desc())
        .limit(100)
    )
    for scan in scans:
        if not scan.finished_at:
            continue
        for kind in scan.kinds or [k for _, k in TOPICS.values() if k not in ALL_BUT]:
            out.setdefault(kind, scan.finished_at)
    return out


async def found(db: AsyncSession) -> list[Found]:
    """What the Troubleshooting topics find now, on every enabled cluster that was collected."""
    rule_settings = await rule_configs(db)
    now = datetime.now(UTC)
    out: list[Found] = []
    clusters = list(await db.scalars(select(Cluster).where(Cluster.enabled.is_(True)).order_by(Cluster.name)))
    for cluster in clusters:
        if cluster.status == "pending":
            continue
        facts = await load_cluster(db, cluster, now)
        scanned = await _scanned(db, cluster)
        reachable = cluster.status == "ok"
        for topic, (rules, scan) in TOPICS.items():
            for key in rules:
                if not reachable and key != COLLECTION_RULE:
                    continue  # what was stored is not the cluster as it is now
                spec = RULES[key]
                values = (rule_settings.get(key) or RuleConfig(values=dict(spec.defaults))).values
                try:
                    findings = list(spec.check(facts, values))
                except Exception as exc:  # one broken rule must not hide the others
                    log.warning("troubleshooting.rule_failed", rule=key, cluster=cluster.slug, error=str(exc))
                    continue
                by = RULE_SCAN.get(key, scan)
                for finding in findings:
                    out.append(
                        Found(
                            topic,
                            finding,
                            cluster,
                            apply_for(finding),
                            server_for(finding),
                            by,
                            scanned.get(by),
                        )
                    )
    return out


def automation_name(slug: str) -> str:
    spec = BUILTIN.get(slug)
    return t(spec.name) if spec else slug


def text(value: Any, *, isolate: bool = True) -> str | None:
    """A finding's message in the reader's language."""
    return i18n.render(i18n.to_json(value), isolate=isolate)
