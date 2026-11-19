"""The "Test" of an audit source: may the portal read it, what shape are its events, and whose are they."""

from typing import Any

from esm.audit import events as ev
from esm.audit.describe import change_text
from esm.audit.tail import SOURCE_EXCLUDES, newest_document
from esm.db.models import Cluster
from esm.es.client import ESClient, ESError
from esm.i18n import t

SAMPLES = 5
UUID_FIELD = {ev.RAW: "cluster.uuid", ev.ECS: "elasticsearch.cluster.uuid"}


async def can_read(es: ESClient, pattern: str) -> tuple[bool, str | None]:
    try:
        data = await es.post(
            "/_security/user/_has_privileges",
            {"index": [{"names": [pattern], "privileges": ["read", "view_index_metadata"]}]},
        )
    except ESError as exc:
        reason = exc.reason.lower()
        if "security" in reason and ("disabled" in reason or "not enabled" in reason):
            return True, None
        return False, f"{exc.error_type}: {exc.reason}"[:300]
    if (data or {}).get("has_all_requested"):
        return True, None
    return False, (
        t(
            "The portal's account on this cluster may not read {pattern}. Give it the esm_audit_reader role "
            "(deploy/es-setup/README.md, section 7).",
            pattern=pattern,
        )
    )


async def check(es: ESClient, pattern: str, profile: str, clusters: list[Cluster]) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "warnings": [], "clusters": [], "samples": []}
    readable, problem = await can_read(es, pattern)
    if not readable:
        result["error"] = problem
        return result
    newest = await newest_document(es, pattern)
    if newest is None:
        result["ok"] = True
        result["warnings"].append(
            t(
                "Nothing matches {pattern} yet. ES Manager starts reading as soon as audit events arrive: "
                "check that Filebeat (or Elastic Agent) ships the clusters' audit logs here.",
                pattern=pattern,
            )
        )
        return result
    source = newest.get("_source") or {}
    detected = ev.detect(ev.flatten(source))
    shape = profile if profile in ev.PROFILES else detected
    result.update(profile=shape, detected_profile=detected, newest_at=source.get("@timestamp"))
    if shape == ev.ECS and "event.ingested" not in ev.flatten(source):
        result["warnings"].append(
            t(
                "These documents have no event.ingested, so they are read in @timestamp order: events that "
                "reach the stream late (a shipper catching up) may be missed."
            )
        )
    day = await es.post(
        f"/{pattern}/_search",
        {
            "size": 0,
            "query": {"range": {"@timestamp": {"gte": "now-1d"}}},
            "track_total_hits": True,
            "aggs": {
                "uuids": {"terms": {"field": UUID_FIELD[shape], "size": 50, "missing": "-"}},
                # Refusals, failures and changes say more about a stream than its routine reads.
                "notable": {
                    "filter": {"bool": {"must_not": [{"term": {"event.action": "access_granted"}}]}},
                    "aggs": {
                        "newest": {
                            "top_hits": {
                                "size": SAMPLES,
                                "sort": [{"@timestamp": "desc"}],
                                "_source": {"excludes": SOURCE_EXCLUDES},
                            }
                        }
                    },
                },
            },
        },
    )
    result["events_last_day"] = (day.get("hits", {}).get("total") or {}).get("value", 0)
    if not result["events_last_day"]:
        result["warnings"].append(
            t(
                "No audit events in the last 24 hours (the newest is from {newest_at}).",
                newest_at=result["newest_at"],
            )
        )
    aggs = day.get("aggregations", {})
    by_uuid = {c.cluster_uuid: c for c in clusters if c.cluster_uuid}
    for bucket in (aggs.get("uuids") or {}).get("buckets", []):
        cluster = by_uuid.get(bucket["key"])
        result["clusters"].append(
            {
                "uuid": None if bucket["key"] == "-" else bucket["key"],
                "events": bucket["doc_count"],
                "cluster_id": cluster.id if cluster else None,
                "cluster": cluster.name if cluster else None,
            }
        )
    for hit in ((aggs.get("notable") or {}).get("newest") or {}).get("hits", {}).get("hits", []):
        event = ev.parse(hit, shape)
        if event is None:
            continue
        who = ev.principal(event)
        result["samples"].append(
            {
                "ts": event.ts.isoformat(),
                "who": who.name if who else None,
                "event_action": event.event_action,
                # A security change names what changed; its author is on another event of the request.
                "action": change_text(event.change) if event.change else ev.normalize_action(event.action),
                "cluster": by_uuid[event.cluster_uuid].name if event.cluster_uuid in by_uuid else None,
            }
        )
    if result["clusters"] and not any(c["cluster_id"] for c in result["clusters"]):
        result["warnings"].append(
            t(
                "None of these events belong to a cluster this portal knows (matched by cluster uuid). They "
                "are "
                "read, but only events of registered clusters are kept."
            )
        )
    result["ok"] = True
    return result
