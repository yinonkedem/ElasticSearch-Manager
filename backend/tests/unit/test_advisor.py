"""Advisor rules on hand-made cluster facts: each one finds its problem, says how to fix it, and stays quiet
otherwise. Plus rule settings, and the capacity forecast and CSV helpers of the reports."""

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import esm.advisor.rules  # noqa: F401 - registers the rules
from esm.advisor.engine import english
from esm.advisor.facts import ClusterFacts, Commitment, FleetFacts
from esm.advisor.rule import RULES, Finding, configs, run_cluster_rules
from esm.api.routers.reports import _cell
from esm.db.models import ChangeEvent, Cluster, Environment, EsDataStream, EsFamily, EsIndex, EsNode, EsObject
from esm.onboarding.form import Dataset
from esm.reports.capacity import forecast, slope

NOW = datetime(2026, 11, 18, 10, 0, tzinfo=UTC)
GB = 1024**3
PROD = Environment(slug="prod", name="Production", is_production=True)
DEV = Environment(slug="dev", name="Development", is_production=False)


def cluster(**fields: Any) -> Cluster:
    defaults: dict[str, Any] = {
        "id": 1,
        "slug": "prod-a",
        "name": "Prod A",
        "version": "9.5.6",
        "license_type": "platinum",
        "license_expires_at": None,
        "health": "green",
        "status": "ok",
        "status_message": None,
        "last_seen_at": NOW,
        "environment": PROD,
    }
    return Cluster(**(defaults | fields))


def node(
    name: str, roles: tuple[str, ...] = ("data", "master"), version: str = "9.5.6", **stats: Any
) -> EsNode:
    return EsNode(cluster_id=1, node_id=name, name=name, roles=list(roles), version=version, stats=stats)


def index(name: str, family: str, **fields: Any) -> EsIndex:
    defaults: dict[str, Any] = {
        "cluster_id": 1,
        "uuid": name,
        "name": name,
        "family_key": family,
        "primaries": 1,
        "replicas": 1,
        "pri_store_bytes": 10 * GB,
        "docs_count": 1000,
        "top_level_docs": None,
        "created_at_es": NOW - timedelta(days=10),
        "hidden": False,
        "system": False,
        "status": "open",
        "settings": {},
        "lifecycle": None,
        "lifecycle_error": None,
    }
    return EsIndex(**(defaults | fields))


def family(key: str, **fields: Any) -> EsFamily:
    name = key.split(":", 1)[-1]
    defaults: dict[str, Any] = {
        "cluster_id": 1,
        "key": key,
        "name": name,
        "kind": "standalone",
        "pattern": name,
        "index_count": 1,
        "store_bytes": 10 * GB,
        "pri_store_bytes": 5 * GB,
        "shards": 2,
        "docs_count": 1000,
        "hidden": False,
        "project_id": None,
        "lifecycle_policy": None,
        "lifecycle_errors": 0,
        "type_conflicts": {},
        "max_field_count": 20,
        "fields_limit": 1000,
        "content": "search",
        "ds_type": None,
        "index_mode": "standard",
        "template": None,
        "oldest_created_at": NOW - timedelta(days=10),
        "newest_index": name,
        "field_usage": None,
        "field_usage_since": None,
        "indexing_rate": 0.0,
        "search_rate": 0.0,
    }
    return EsFamily(**(defaults | fields))


def obj(kind: str, name: str, body: dict[str, Any], **fields: Any) -> EsObject:
    defaults: dict[str, Any] = {
        "cluster_id": 1,
        "kind": kind,
        "name": name,
        "body": body,
        "info": {},
        "managed_by_esm": False,
        "builtin": False,
        "first_seen_at": NOW - timedelta(days=30),
    }
    return EsObject(**(defaults | fields))


def facts(**fields: Any) -> ClusterFacts:
    the_cluster = fields.pop("cluster", None) or cluster()
    out = ClusterFacts(
        cluster=the_cluster,
        environment=the_cluster.environment.slug,
        production=the_cluster.environment.is_production,
        now=NOW,
    )
    out.nodes = [node("n1"), node("n2"), node("n3")]
    out.summary = {"health": {"active_shards": 30, "unassigned_shards": 0}}
    out.objects["slm_policy"].append(
        obj("slm_policy", "nightly", {}, info={"last_success": {"time": NOW.timestamp() * 1000}})
    )
    for name, value in fields.items():
        if name == "objects":
            for row in value:
                out.objects[row.kind].append(row)
        else:
            setattr(out, name, value)
    return out


def found(key: str, the_facts: Any, **values: Any) -> list[Finding]:
    """What a rule finds, its texts as the English the portal stores (rules return messages)."""
    spec = RULES[key]
    return [english_texts(f) for f in spec.check(the_facts, {**spec.defaults, **values})]


def english_texts(finding: Finding) -> Finding:
    return dataclasses.replace(
        finding,
        title=english(finding.title),
        detail=english(finding.detail),
        fix=english(finding.fix, code=True) if finding.fix else None,
        fix_note=english(finding.fix_note) if finding.fix_note else None,
    )


# ---------------------------------------------------------------- shards
def test_small_shards_are_found_per_pattern_with_a_fix() -> None:
    f = facts(
        families=[family("idx:tiny-shards", shards=12)],
        indices=[index("tiny-shards", "idx:tiny-shards", primaries=12, pri_store_bytes=50_000)],
    )
    [finding] = found("shards.small", f)
    assert finding.severity == "warning" and finding.title == "tiny-shards: 12 primary shards for 48.8 KB"
    assert "_shrink/tiny-shards-shrunk" in (finding.fix or "")
    two = facts(
        families=[family("idx:orders")],
        indices=[index("orders", "idx:orders", primaries=2, pri_store_bytes=1000)],
    )
    assert found("shards.small", two)[0].severity == "info"
    # The index a data stream writes to may still grow: not judged.
    stream = facts(
        families=[family("ds:logs-x", kind="data_stream")],
        indices=[index(".ds-logs-x-1", "ds:logs-x", primaries=3, pri_store_bytes=1000, hidden=False)],
    )
    assert found("shards.small", stream) == []


def test_big_shards_and_shards_per_node() -> None:
    big = facts(families=[family("idx:huge")], indices=[index("huge", "idx:huge", pri_store_bytes=80 * GB)])
    assert found("shards.large", big)[0].title.startswith("huge: primary shards of 80.0 GB")
    crowded = facts(summary={"health": {"active_shards": 2900, "unassigned_shards": 0}})
    [finding] = found("shards.per_node", crowded)  # 3 nodes x 1,000
    assert finding.severity == "critical" and "2,900 of 3,000" in finding.title
    assert found("shards.per_node", facts()) == []


def test_uneven_shards_and_cluster_health() -> None:
    uneven = facts(nodes=[node("a", shards=200), node("b", shards=40)])
    assert found("shards.imbalance", uneven)[0].evidence["shards_per_node"] == {"a": 200, "b": 40}
    yellow = facts(
        cluster=cluster(health="yellow"),
        summary={"health": {"unassigned_shards": 1}, "shards": {"unassigned": [{"index": "yellow-demo"}]}},
        nodes=[node("only")],
    )
    [finding] = found("cluster.health", yellow)
    assert finding.severity == "warning" and "yellow-demo" in finding.detail
    assert "single-node" in (finding.fix_note or "")


# ---------------------------------------------------------------- lifecycle
def test_time_based_data_without_deletion() -> None:
    daily = family("tpl:app-legacy", kind="template", index_count=11, content="logs", store_bytes=116_000)
    stream = family("ds:logs-a", kind="data_stream", lifecycle_policy="logs")
    kept = family("ds:metrics-b", kind="data_stream")
    deleting = family("ds:logs-c", kind="data_stream", lifecycle_policy="logs-30d")
    f = facts(
        families=[daily, stream, kept, deleting],
        data_streams={
            "metrics-b": EsDataStream(name="metrics-b", lifecycle={"enabled": True, "data_retention": "30d"})
        },
        objects=[
            obj("ilm_policy", "logs", {"phases": {"hot": {"actions": {"rollover": {"max_age": "30d"}}}}}),
            obj(
                "ilm_policy",
                "logs-30d",
                {"phases": {"delete": {"min_age": "30d", "actions": {"delete": {}}}}},
            ),
        ],
    )
    by_key = {x.object_key: x for x in found("lifecycle.missing", f)}
    assert set(by_key) == {"tpl:app-legacy", "ds:logs-a"}
    assert by_key["tpl:app-legacy"].severity == "info"  # small and few
    assert by_key["ds:logs-a"].severity == "warning" and "never deletes" in by_key["ds:logs-a"].title
    assert "_ilm/policy" in (by_key["ds:logs-a"].fix or "")


def test_lifecycle_errors_and_stuck_rollovers() -> None:
    broken = family("rollover:broken-ilm-*", kind="rollover", lifecycle_policy="broken", lifecycle_errors=1)
    f = facts(
        families=[broken, family("ds:logs-old", kind="data_stream", lifecycle_policy="daily")],
        indices=[
            index("broken-ilm-000001", "rollover:broken-ilm-*", lifecycle_error="rollover alias is empty"),
            index(".ds-logs-old-1", "ds:logs-old", created_at_es=NOW - timedelta(days=9)),
        ],
        objects=[
            obj("ilm_policy", "daily", {"phases": {"hot": {"actions": {"rollover": {"max_age": "1d"}}}}})
        ],
    )
    [error] = found("lifecycle.error", f)
    assert "rollover alias is empty" in error.detail and "_ilm/retry" in (error.fix or "")
    stuck = found("lifecycle.rollover_stuck", f)
    assert [s.object_key for s in stuck] == ["ds:logs-old"]  # the broken one is explained by its error


def test_data_kept_longer_than_the_request_declared() -> None:
    dataset = Dataset(name="events", use_case="logs", retention_days=14)
    f = facts(
        families=[
            family("ds:logs-shop.events-prod", kind="data_stream", oldest_created_at=NOW - timedelta(days=40))
        ],
        commitments=[Commitment(5, "REQ-2026-0007", dataset, "ds:logs-shop.events-prod")],
    )
    [finding] = found("lifecycle.retention", f)
    assert "REQ-2026-0007" in finding.detail and finding.project_id == 5  # the request's project


# ---------------------------------------------------------------- mappings
def test_field_limit_conflicts_and_growth() -> None:
    near = family("idx:events-dynamic", max_field_count=971, fields_limit=1000)
    conflict = family(
        "tpl:app-legacy",
        template="app-legacy",
        type_conflicts={"status": {"long": ["app-legacy-1"], "keyword": ["app-legacy-2"]}},
    )
    added = [{"path": f"attr_{n}", "type": "long"} for n in range(120)]
    change = ChangeEvent(
        id=1, kind="index.mapping_changed", family_key="idx:events-dynamic", details={"added": added}
    )
    f = facts(families=[near, conflict], changes=[change])
    [limit] = found("mapping.field_limit", f)
    assert limit.severity == "critical" and limit.title == "events-dynamic: 971 of 1,000 fields (97%)"
    [types] = found("mapping.type_conflict", f)
    assert (
        types.title == "app-legacy: status has more than one type" and "long in app-legacy-1" in types.detail
    )
    [growth] = found("mapping.growth", f)
    assert growth.title == "events-dynamic: 120 new fields in a week"


def test_unused_fields_need_time_to_say() -> None:
    usage = {"a": {"any": 3}, "b": {"any": 0}}
    young = family(
        "idx:wide", max_field_count=200, field_usage=usage, field_usage_since=NOW - timedelta(days=2)
    )
    assert found("mapping.unused", facts(families=[young])) == []
    old = family(
        "idx:wide", max_field_count=200, field_usage=usage, field_usage_since=NOW - timedelta(days=20)
    )
    assert (
        found("mapping.unused", facts(families=[old]))[0].title
        == "wide: 199 of 200 fields not used in 20 days"
    )


def test_managed_objects_changed_outside_es_manager() -> None:
    template = obj(
        "index_template",
        "shop.events",
        {"_meta": {"managed_by": "esm", "project": "shop", "request_id": "REQ-2026-0007"}},
        managed_by_esm=True,
    )
    by_dana = ChangeEvent(
        id=7,
        kind="index_template.updated",
        object_name="shop.events",
        summary="Index template shop.events updated (priority)",
        actor={"status": "found", "user": "dana"},
    )
    by_portal = ChangeEvent(
        id=8,
        kind="index_template.updated",
        object_name="shop.events",
        summary="x",
        actor={"status": "found", "user": "elastic", "via": "ES Manager"},
    )
    [finding] = found("objects.changed_outside", facts(objects=[template], changes=[by_dana, by_portal]))
    assert (
        finding.title == "shop.events: changed outside ES Manager by dana"
        and "REQ-2026-0007" in finding.detail
    )


# ---------------------------------------------------------------- modes
def test_logs_outside_data_streams_and_better_modes() -> None:
    f = facts(
        families=[
            family("tpl:app-legacy", kind="template", content="logs"),
            family(
                "ds:logs-std", kind="data_stream", ds_type="logs", content="logs", pri_store_bytes=100 * GB
            ),
            family("ds:metrics-std", kind="data_stream", ds_type="metrics", content="metrics"),
            family("ds:logs-ok", kind="data_stream", ds_type="logs", index_mode="logsdb"),
        ]
    )
    assert [x.object_key for x in found("modes.logs_in_indices", f)] == ["tpl:app-legacy"]
    [logsdb] = found("modes.logsdb", f)
    assert logsdb.object_key == "ds:logs-std" and logsdb.evidence["saving"] == 0.32  # Platinum: stored source
    assert [x.object_key for x in found("modes.tsds", f)] == ["ds:metrics-std"]
    old = facts(cluster=cluster(version="8.15.0"), families=f.families)
    assert found("modes.logsdb", old) == []


# ---------------------------------------------------------------- resilience
def test_replicas_single_nodes_and_blocks() -> None:
    f = facts(
        families=[family("idx:orders")],
        indices=[
            index("orders", "idx:orders", replicas=0),
            index(
                "orders-2", "idx:orders", settings={"index": {"blocks": {"read_only_allow_delete": "true"}}}
            ),
        ],
    )
    [replicas] = found("resilience.no_replicas", f)
    assert replicas.severity == "warning" and "orders" in replicas.detail
    [blocked] = found("resilience.read_only", f)
    assert blocked.severity == "critical"
    alone = facts(nodes=[node("only")])
    assert found("resilience.no_replicas", alone) == []  # one node can never hold replicas
    assert found("resilience.single_node", alone)[0].title == "Prod A: one data node in production"
    dev = facts(cluster=cluster(environment=DEV), nodes=[node("only")])
    assert found("resilience.single_node", dev) == []


def test_disk_heap_and_rejections() -> None:
    f = facts(
        nodes=[
            node("full", disk_pct=91.0, disk_available=10 * GB, disk_total=100 * GB),
            node("busy", heap_pct=95, write_rejected=12, uptime_ms=3 * 86_400_000),
            node("fine", disk_pct=40.0, heap_pct=50),
        ]
    )
    [full] = found("resilience.disk", f)
    assert full.severity == "critical" and full.object_key == "full"
    assert found("resilience.heap", f)[0].object_key == "busy"
    [rejected] = found("resilience.rejections", f)
    assert rejected.title == "busy: 12 writes rejected" and rejected.severity == "warning"


def test_snapshots_license_and_versions() -> None:
    nothing = facts()
    nothing.objects["slm_policy"].clear()
    assert found("snapshots.missing", nothing)[0].title == "Prod A: no snapshot policy and no repository"
    failing = facts()
    failing.objects["slm_policy"] = [
        obj(
            "slm_policy",
            "nightly",
            {},
            info={
                "last_success": {"time": 1},
                "last_failure": {"time": 2, "details": "repository is read-only"},
            },
        )
    ]
    [failed] = found("snapshots.failing", failing)
    assert failed.severity == "critical" and "repository is read-only" in failed.detail
    expiring = facts(cluster=cluster(license_type="trial", license_expires_at=NOW + timedelta(days=24)))
    assert found("license.expiring", expiring)[0].title == "Prod A: trial license expires in 24 days"
    mixed = facts(nodes=[node("a", version="8.19.25"), node("b", version="9.5.6")])
    assert found("version.mixed", mixed)[0].title == "Prod A: nodes on 2 versions"
    assert found("version.old", facts(cluster=cluster(version="7.17.25")))[0].severity == "warning"
    down = facts(cluster=cluster(status="unreachable", last_seen_at=NOW - timedelta(hours=1)))
    assert found("collection.failing", down)[0].severity == "critical"


# ---------------------------------------------------------------- security and governance
def test_keys_superusers_and_audit() -> None:
    f = facts(
        objects=[
            obj("api_key", "k1", {"name": "orders-sync", "username": "elastic", "expiration": None}),
            obj("api_key", "k2", {"name": "payments-ingest", "expiration": 1802254614949}),
            obj("user", "dev-bob", {"roles": ["superuser"]}),
            obj("user", "elastic", {"roles": ["superuser"]}),
            obj("role_mapping", "admins", {"roles": ["superuser"], "rules": {"field": {"groups": "cn=ops"}}}),
        ]
    )
    assert [x.title for x in found("security.key_no_expiry", f)] == ["API key orders-sync never expires"]
    assert {x.object_key for x in found("security.superuser", f)} == {"dev-bob", "admins"}
    assert found("security.superuser", f, allowed=["elastic", "dev-bob", "admins"]) == []
    assert found("security.audit", f)[0].title == "Prod A: no audit log read"
    stale = facts(audit_since=NOW - timedelta(days=5), audit_seen_at=NOW - timedelta(hours=6))
    assert found("security.audit", stale)[0].severity == "warning"
    basic = facts(cluster=cluster(license_type="basic"))
    assert found("security.audit", basic) == []


def test_unused_credentials_only_when_the_audit_log_goes_back_far_enough() -> None:
    users = [obj("user", "old-app", {"roles": ["reader"]})]
    assert found("security.unused", facts(objects=users, audit_since=NOW - timedelta(days=7))) == []
    [idle] = found("security.unused", facts(objects=users, audit_since=NOW - timedelta(days=120)))
    assert idle.evidence["unused"] == ["user old-app"]


def test_unowned_data_and_more_than_declared() -> None:
    f = facts(families=[family("idx:orphan", store_bytes=5 * GB), family("idx:owned", project_id=3)])
    [orphans] = found("governance.unowned", f)
    assert orphans.evidence["patterns"] == ["idx:orphan"]
    dataset = Dataset(name="events", use_case="logs", gb_per_day=1, retention_days=7)
    big = facts(
        families=[
            family("ds:logs-shop.events-prod", kind="data_stream", pri_store_bytes=200 * GB, project_id=5)
        ],
        commitments=[Commitment(5, "REQ-2026-0007", dataset, "ds:logs-shop.events-prod")],
    )
    [over] = found("governance.over_declared", big)
    assert over.project_id == 5 and "REQ-2026-0007" in over.detail


def test_version_drift_across_an_environment() -> None:
    clusters = [
        cluster(id=1, name="Prod A", version="9.5.6"),
        cluster(id=2, slug="prod-b", name="Prod B", version="8.19.25"),
    ]
    [drift] = found("version.drift", FleetFacts(clusters, NOW))
    assert drift.object_key == "prod" and drift.evidence["versions"] == {
        "8.19": ["Prod B"],
        "9.5": ["Prod A"],
    }


# ---------------------------------------------------------------- settings and engine pieces
def test_admins_tune_rules_per_environment() -> None:
    stored = {
        "rules": {
            "mapping.field_limit": {"values": {"warn_ratio": 0.5, "unknown": 1}},
            "resilience.single_node": {"off_in": ["prod"]},
            "shards.small": {"enabled": False},
        }
    }
    config = configs(stored)
    assert config["mapping.field_limit"].values == {"warn_ratio": 0.5, "critical_ratio": 0.95}
    f = facts(nodes=[node("only")], families=[family("idx:half", max_field_count=600)])
    findings, errors = run_cluster_rules(f, config)
    keys = {x.rule for x in findings}
    assert "mapping.field_limit" in keys and "resilience.single_node" not in keys and not errors


def test_a_broken_rule_does_not_hide_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(facts: ClusterFacts, values: dict[str, Any]) -> list[Finding]:
        raise RuntimeError("boom")

    spec = RULES["shards.imbalance"]
    monkeypatch.setitem(RULES, "shards.imbalance", type(spec)(**{**spec.__dict__, "check": broken}))
    findings, errors = run_cluster_rules(facts(nodes=[node("only")]), configs(None))
    assert errors == ["shards.imbalance: boom"] and any(x.rule == "resilience.single_node" for x in findings)


# ---------------------------------------------------------------- reports
def test_capacity_trend_and_forecast() -> None:
    day = 86_400_000
    points = [(n * day, 100.0 * GB + n * 2 * GB) for n in range(10)]
    per_day = slope(points)
    assert per_day == pytest.approx(2 * GB)
    assert forecast(50 * GB, per_day) == pytest.approx(25.0)  # 50 GB left before the low watermark
    assert forecast(50 * GB, -1.0) is None and slope(points[:2]) is None


def test_csv_cells_never_run_as_formulas() -> None:
    assert _cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _cell("orders") == "orders"
    assert _cell(["a", "b"]) == "a, b" and _cell(3) == 3


# ---------------------------------------------------------------- indices nobody uses, and force merges
def quiet(name: str, family_key: str | None, searched: float, written: float, **fields: Any) -> EsIndex:
    """An index the scans saw: no search for `searched` days, no write for `written` days."""
    return index(
        name,
        family_key,  # type: ignore[arg-type]
        last_seen_at=NOW,
        no_search_since=NOW - timedelta(days=searched),
        no_write_since=NOW - timedelta(days=written),
        **({"store_bytes": 20 * GB} | fields),
    )


def test_indices_nobody_uses_are_judged_by_their_whole_pattern() -> None:
    f = facts(
        families=[family("dated:orders", kind="dated", name="orders-*", pattern="orders-*")],
        indices=[
            quiet("orders-2026.09", "dated:orders", 45, 60),
            quiet("orders-2026.10", "dated:orders", 40, 50),
        ],
    )
    [finding] = found("indices.unused", f)
    assert finding.title == "orders-*: no searches or writes for 40 days (2 indices)"
    assert "from 2026-10-09 to 2026-11-18" in finding.detail
    assert "DELETE orders-2026.09,orders-2026.10" in (finding.fix or "")
    assert "PUT _snapshot/REPOSITORY/unused-orders-2026-11-18" in (finding.fix or "")  # no * in the name
    assert finding.severity == "info"
    # One index of the pattern still searched: the pattern is in use.
    f.indices[1] = quiet("orders-2026.10", "dated:orders", 3, 50)
    assert found("indices.unused", f) == []
    # Not known yet (the scans have not compared two counters), closed, or Elasticsearch's own: not judged.
    unknown = index("new", "idx:new", last_seen_at=NOW, no_search_since=None, no_write_since=None)
    closed = quiet("old", "idx:old", 90, 90, status="close")
    system = quiet(".tasks", "idx:.tasks", 90, 90, system=True)
    assert found("indices.unused", facts(indices=[unknown, closed, system])) == []
    # A big unused index, alone: a warning, and its own name.
    [big] = found("indices.unused", facts(indices=[quiet("archive", None, 100, 100, store_bytes=200 * GB)]))
    assert big.severity == "warning" and big.title == "archive: no searches or writes for 100 days"


def test_an_unused_data_stream_is_deleted_as_a_stream() -> None:
    stream = EsDataStream(cluster_id=1, name="logs-old-default", hidden=False, system=False)
    f = facts(
        families=[family("ds:logs-old-default", kind="data_stream")],
        data_streams={"logs-old-default": stream},
        indices=[
            quiet(
                ".ds-logs-old-default-2026.09.01-000001",
                "ds:logs-old-default",
                40,
                40,
                data_stream="logs-old-default",
                hidden=True,
            ),
        ],
    )
    [finding] = found("indices.unused", f)
    assert "DELETE _data_stream/logs-old-default" in (finding.fix or "")


def test_indices_done_being_written_can_be_force_merged() -> None:
    policy = obj("ilm_policy", "merges", {"policy": {"phases": {"warm": {"actions": {"forcemerge": {}}}}}})
    f = facts(
        families=[family("dated:events", kind="dated", name="events-*")],
        objects=[policy],
        indices=[
            quiet("events-1", "dated:events", 0, 10, primaries=2, pri_segments=30),  # 15 per shard
            quiet("events-2", "dated:events", 0, 10, primaries=1, pri_segments=1),  # merged already
            quiet("events-3", "dated:events", 0, 1, primaries=1, pri_segments=20),  # written to yesterday
            quiet(
                "events-4",
                "dated:events",
                0,
                10,
                primaries=1,
                pri_segments=20,
                aliases=[{"alias": "events", "is_write_index": True}],
            ),  # the write index
            quiet(
                "events-5",
                "dated:events",
                0,
                10,
                primaries=1,
                pri_segments=20,
                lifecycle={"manager": "ilm", "policy": "merges"},
            ),  # its lifecycle merges it
            quiet(
                "events-6",
                "dated:events",
                0,
                10,
                primaries=1,
                pri_segments=20,
                settings={"index.store.type": "snapshot"},
            ),  # a searchable snapshot
            quiet(
                "events-7", "dated:events", 0, 10, primaries=1, pri_segments=20, pri_store_bytes=1000
            ),  # tiny
        ],
    )
    [finding] = found("indices.forcemerge", f)
    assert finding.title == "events-1: 15 segments per shard, no writes any more"
    assert finding.evidence["indices"] == ["events-1"]
    assert "POST events-1/_forcemerge?max_num_segments=1" in (finding.fix or "")
    assert '"index.blocks.write": true' in (finding.fix or "")
    assert finding.severity == "info"
    # Not known yet whether it is still written to: not judged.
    unknown = index("x", "idx:x", last_seen_at=NOW, no_write_since=None, primaries=1, pri_segments=40)
    assert found("indices.forcemerge", facts(indices=[unknown])) == []
