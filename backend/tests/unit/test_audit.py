"""Who did what: audit events in both shapes, requests, what is kept, sentences, and matching changes."""

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from esm.audit import events as ev
from esm.audit import explorer
from esm.audit.aggregate import Digester, Target
from esm.audit.correlate import RULES, decide, window_start
from esm.audit.describe import describe
from esm.audit.tail import Resolver, noise_filter, own_principals, seen_clusters, window_query
from esm.crypto import SecretBox, generate_key
from esm.db.models import ChangeEvent, Cluster

FIXTURES = Path(__file__).parent.parent / "fixtures" / "audit"
OWN = frozenset({"user:esm-monitor", "user:esm-telemetry"})


def hits(name: str) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = json.loads((FIXTURES / f"{name}.json").read_text())
    return loaded


def parsed(name: str) -> list[ev.AuditEvent]:
    out = [ev.parse(hit, "auto") for hit in hits(name)]
    assert all(out), "every captured document is an audit event"
    return [e for e in out if e]


def digest(name: str) -> Any:
    digester = Digester(own_principals=OWN)
    for event in parsed(name):
        digester.add(1, event)
    return digester.finish()


# ---------------------------------------------------------------- reading both shapes
def test_shapes_are_detected() -> None:
    assert {ev.detect(ev.flatten(h["_source"])) for h in hits("raw-prod-a")} == {ev.RAW}
    assert {ev.detect(ev.flatten(h["_source"])) for h in hits("ecs-dev")} == {ev.ECS}


def test_dotted_and_nested_names_read_the_same() -> None:
    nested = {"event": {"action": "access_granted", "type": "transport"}, "user": {"name": "a"}}
    dotted = {"event.action": "access_granted", "event.type": "transport", "user.name": "a"}
    assert (
        ev.flatten(nested)
        == ev.flatten(dotted)
        == {
            "event.action": "access_granted",
            "event.type": "transport",
            "user.name": "a",
        }
    )


def test_a_raw_line_says_who_did_what_where() -> None:
    delete = next(e for e in parsed("raw-prod-a") if e.user == "dev-bob")
    assert delete.action == "indices:admin/delete" and delete.indices == ("app-legacy-2026.11.05",)
    assert (
        delete.outcome == ev.SUCCESS and delete.origin_ip == "172.19.0.1" and delete.realm == "default_native"
    )
    # The event's own time ("2026-11-15T07:59:43,767+0000"), not when the shipper read it.
    assert delete.ts == datetime(2026, 11, 15, 7, 59, 43, 767000, tzinfo=UTC)
    assert delete.cluster_uuid == "kuBxNS9VTUmYHiHOSX6R7Q"


def test_ecs_fields_and_the_original_line_agree() -> None:
    """The module keeps the original line in `message`; without it the ECS fields must say the same."""
    checked = 0
    for hit in hits("ecs-dev"):
        whole = ev.parse(hit, ev.ECS)
        source = {k: v for k, v in hit["_source"].items() if k != "message"}
        fields_only = ev.parse({**hit, "_source": source}, ev.ECS)
        assert whole and fields_only
        for attribute in (
            "layer",
            "event_action",
            "action",
            "indices",
            "request_id",
            "cluster_uuid",
            "api_key_id",
        ):
            assert getattr(whole, attribute) == getattr(fields_only, attribute), attribute
        if whole.layer != ev.SECURITY_CHANGE:
            assert whole.user == fields_only.user and whole.origin_ip == fields_only.origin_ip
        else:
            # The module renames put_user's target into user.name: it is never taken for the author.
            assert fields_only.user is None
        checked += 1
    assert checked == len(hits("ecs-dev"))


@pytest.mark.parametrize(
    ("action", "category"),
    [
        ("indices:data/read/search", ev.READ),
        ("indices:data/write/bulk[s]", ev.WRITE),
        ("indices:admin/delete", ev.ADMIN),
        ("indices:admin/mappings/get", ev.MONITOR),
        ("indices:admin/resolve/index", ev.MONITOR),
        ("indices:admin/data_stream/lifecycle/explain", ev.MONITOR),
        ("cluster:admin/ilm/put", ev.ADMIN),
        ("cluster:admin/xpack/security/role/put", ev.SECURITY),
        ("cluster:admin/xpack/security/user/change_password", ev.SECURITY),
        ("cluster:admin/xpack/security/api_key/query", ev.MONITOR),
        ("cluster:admin/xpack/security/token/create", ev.AUTH),
        ("cluster:monitor/health", ev.MONITOR),
        ("internal:cluster/coordination/join", ev.OTHER),
    ],
)
def test_categories(action: str, category: str) -> None:
    assert ev.category(ev.normalize_action(action), "access_granted", "transport") == category


def test_actions_are_named_without_their_sub_requests() -> None:
    assert ev.normalize_action("indices:data/write/bulk[s][p]") == "indices:data/write/bulk"
    assert ev.normalize_action("indices:data/read/search[phase/query]") == "indices:data/read/search"
    assert ev.normalize_action("indices:data/write/index:op_type/create") == "indices:data/write/index"


def test_principals() -> None:
    base = {"doc_id": "x", "ts": datetime.now(UTC), "layer": "transport", "event_action": "access_granted"}
    key = ev.AuditEvent(**base, user="elastic", auth_type="API_KEY", api_key_id="k1", api_key_name="writer")
    assert ev.principal(key) == ev.Principal("apikey:k1", "api_key", "writer", None, "elastic")
    service = ev.AuditEvent(**base, user="elastic/kibana", auth_type="TOKEN")
    assert ev.principal(service) == ev.Principal("user:elastic/kibana", "service", "elastic/kibana")
    anonymous = ev.AuditEvent(**{**base, "event_action": "anonymous_access_denied"})
    assert ev.principal(anonymous) == ev.ANONYMOUS
    assert ev.origin_ip("[::1]:54894") == "::1" and ev.origin_ip("172.19.0.1:58906") == "172.19.0.1"


# ---------------------------------------------------------------- requests, counts and kept events
def test_what_is_kept_from_the_raw_stream() -> None:
    out = digest("raw-prod-a")
    summaries = [e["summary"] for e in out.events]
    assert "dev-bob deleted index app-legacy-2026.11.05" in summaries
    assert "dev-alice was refused a search or read on catalog-products" in summaries
    assert summaries.count("Failed sign-in as dev-alice from 172.19.0.1") == 4
    # Security changes do not name their author: the transport event of the same request does.
    assert "elastic saved role shipping-writer" in summaries
    assert "elastic created API key shipping-reader" in summaries
    assert not any(s.startswith("someone") for s in summaries)
    # ES Manager's own routine requests are left out; their refusals are not.
    assert out.stats["own"] > 0
    assert any(e["principal"]["key"] == "user:esm-monitor" and e["kind"] == "denied" for e in out.events)


def test_requests_are_counted_once_not_per_event() -> None:
    out = digest("raw-prod-a")
    writes = [
        a for a in out.activity if a["principal"]["key"] == "user:dev-alice" and a["category"] == ev.WRITE
    ]
    # Each of alice's bulks wrote 4 events (request, shard, primary, document): each is one request.
    raw_bulks = {
        e.request_id
        for e in parsed("raw-prod-a")
        if e.user == "dev-alice" and e.action == "indices:data/write/bulk"
    }
    assert sum(a["requests"] for a in writes) == len(raw_bulks)
    assert {a["action"] for a in writes} == {"indices:data/write/bulk"}
    assert {a["target"]["name"] for a in writes} == {"logs-payments.api-prod"}


def _event(**fields: Any) -> ev.AuditEvent:
    base: dict[str, Any] = {
        "doc_id": f"i/{fields.get('action')}",
        "ts": datetime(2026, 11, 17, 10, 0, tzinfo=UTC),
        "layer": "transport",
        "event_action": "access_granted",
        "user": "app",
        "realm": "native",
        "origin_type": "rest",
        "origin_ip": "10.0.0.5",
        "request_id": "r1",
        "cluster_uuid": "u1",
    }
    return ev.AuditEvent(**{**base, **fields})


def test_an_index_created_by_a_write_is_kept_and_the_write_counted_once() -> None:
    digester = Digester()
    digester.add(1, _event(action="indices:data/write/bulk", request_name="BulkRequest"))
    digester.add(1, _event(action="indices:admin/auto_create", indices=("orders-2026.11.17",)))
    digester.add(1, _event(action="indices:data/write/bulk[s]", indices=("orders-2026.11.17",)))
    out = digester.finish()
    assert [(a["action"], a["requests"]) for a in out.activity] == [("indices:data/write/bulk", 1)]
    assert [e["summary"] for e in out.events] == ["app created orders-2026.11.17 on first write"]


def test_repeated_refusals_are_counted_but_kept_only_up_to_a_limit() -> None:
    digester = Digester()
    for n in range(30):
        digester.add(
            1,
            _event(
                action="indices:data/read/search",
                event_action="access_denied",
                request_id=f"r{n}",
                indices=("secret",),
            ),
        )
    out = digester.finish()
    assert len(out.events) == 20 and out.stats["repeats_not_kept"] == 10
    assert sum(a["requests"] for a in out.activity if a["outcome"] == ev.DENIED) == 30
    seen = out.principals[(1, "user:app")]
    assert seen.denied == 30 and seen.last_denied is not None


def test_lifecycle_rollover_checks_are_not_kept() -> None:
    digester = Digester()
    digester.add(1, _event(action="indices:admin/rollover", origin_type="local_node", indices=("logs-x",)))
    digester.add(1, _event(action="indices:admin/rollover", request_id="r2", indices=("logs-y",)))
    out = digester.finish()
    assert [e["indices"] for e in out.events] == [["logs-y"]]  # the one a person asked for


# ---------------------------------------------------------------- sentences
def test_sentences() -> None:
    kw: dict[str, Any] = {"actor": "a", "event_action": "access_granted", "targets": []}
    # Without targets, the words that lead to them go too.
    assert describe(kind="admin", action="indices:admin/mapping/put", **kw) == "a changed the mapping"
    assert (
        describe(kind="admin", action="indices:admin/mapping/auto_put", **kw)
        == "a added fields (dynamic mapping)"
    )
    assert describe(
        kind="admin", action="indices:admin/index_template/put", url_path="/_index_template/web", **kw
    ) == ("a saved index template web")
    assert describe(kind="admin", action="cluster:admin/ilm/put", **kw) == "a saved a lifecycle policy"
    assert (
        describe(
            actor="esm-telemetry",
            kind="admin",
            action="indices:admin/settings/update",
            event_action="access_granted",
            targets=[".ds-x"],
            automatic=True,
        )
        == "Elasticsearch changed the settings of .ds-x as esm-telemetry (automatic)"
    )
    refused = {**kw, "event_action": "access_denied", "targets": ["x"]}
    assert (
        describe(kind="denied", action="indices:data/write/bulk", **refused) == "a was refused a write to x"
    )
    assert (
        describe(kind="denied", action="indices:admin/delete", **refused)
        == "a was refused indices:admin/delete on x"
    )
    change = {"change": {"password": {"user": {"name": "bob"}}}}
    assert describe(kind="security", action=None, **kw, **change) == "a changed the password of bob"


# ---------------------------------------------------------------- reading the stream
def test_queries_use_each_shapes_field_names() -> None:
    raw, ecs = json.dumps(noise_filter(ev.RAW)), json.dumps(noise_filter(ev.ECS))
    assert '"action"' in raw and "elasticsearch.audit.action" in ecs
    assert "elasticsearch.audit.origin.type" in ecs and "elasticsearch" not in raw
    rng = window_query(ev.ECS, 1000, 2000)["bool"]["filter"][0]["range"]
    assert rng == {"event.ingested": {"gte": 1000, "lt": 2000, "format": "epoch_millis"}}


def test_names_resolve_to_index_patterns() -> None:
    resolve = Resolver(
        {
            1: {
                "orders-v1": "alias:orders",
                "orders": "alias:orders",
                "logs-app-prod": "ds:logs-app-prod",
                ".ds-logs-app-prod-2026.11.17-000001": "ds:logs-app-prod",
                "logs-web-prod": "ds:logs-web-prod",
                "shared": None,  # an alias over two patterns
            }
        }
    )
    assert resolve(1, ("orders",)) == [Target("alias:orders", "orders")]
    assert resolve(1, ("logs-app*", "-logs-x")) == [Target("ds:logs-app-prod", "logs-app*")]
    assert resolve(1, ("logs-*",)) == [
        Target("ds:logs-app-prod", "logs-*"),
        Target("ds:logs-web-prod", "logs-*"),
    ]
    # Up to three index patterns are named; a wider wildcard stays what it was.
    assert [t.family for t in resolve(1, ("*",))] == ["alias:orders", "ds:logs-app-prod", "ds:logs-web-prod"]
    wide = Resolver({1: {f"idx-{n}": f"idx:{n}" for n in range(4)}})
    assert wide(1, ("idx-*",)) == [Target(None, "idx-*")]
    assert resolve(1, ("shared", "other")) == [Target(None, "shared"), Target(None, "other")]


def test_es_managers_own_accounts_are_known() -> None:
    box = SecretBox.from_setting(generate_key())
    key = base64.b64encode(b"key-id-1:secret").decode()
    clusters = [
        Cluster(credentials_enc=box.encrypt({"username": "esm-monitor", "password": "x"})),
        Cluster(credentials_enc=box.encrypt({"api_key": key})),
    ]
    telemetry = {"credentials_enc": box.encrypt({"username": "esm-telemetry", "password": "y"})}
    assert own_principals(clusters, telemetry, box) == {
        "user:esm-monitor",
        "apikey:key-id-1",
        "user:esm-telemetry",
    }


def test_each_clusters_audit_log_starts_at_its_oldest_event() -> None:
    first = datetime(2026, 11, 17, 8, tzinfo=UTC)
    seen = seen_clusters({}, {"1": first}, "now")
    seen = seen_clusters(seen, {"1": first + timedelta(hours=1), "2": first}, "later")
    assert seen == {
        "1": {"from": first.isoformat(), "seen_at": "later"},
        "2": {"from": first.isoformat(), "seen_at": "later"},
    }


# ---------------------------------------------------------------- matching changes
NOW = datetime(2026, 11, 17, 10, 20, tzinfo=UTC)


def change(kind: str, name: str, **fields: Any) -> ChangeEvent:
    return ChangeEvent(
        ts=NOW,
        cluster_id=1,
        kind=kind,
        object_kind=kind.split(".")[0],
        object_name=name,
        details={},
        **fields,
    )


def kept(action: str, who: str = "dev-bob", minutes: int = 5, **fields: Any) -> dict[str, Any]:
    return {
        "@timestamp": (NOW - timedelta(minutes=minutes)).isoformat(),
        "action": action,
        "outcome": "success",
        "principal": {"key": f"user:{who}", "name": who, "type": "user"},
        "origin": {"ip": "10.0.0.9"},
        "indices": [],
        **fields,
    }


def test_a_delete_is_matched_by_name_even_through_a_wildcard() -> None:
    deleted = change("index.deleted", "app-legacy-2026.11.05")
    rule = RULES[deleted.kind]
    actor = decide(deleted, rule, [kept("indices:admin/delete", indices=["app-legacy-2026.11.0*"])])
    assert actor["status"] == "found" and actor["user"] == "dev-bob" and actor["match"] == "name"
    assert decide(deleted, rule, [kept("indices:admin/delete", indices=["other"])])["status"] == "not_found"


def test_security_changes_are_matched_by_the_object_they_changed() -> None:
    key = change("api_key.created", "shipping-reader (ZXTs56EBevtEsxOuSica)")
    event = kept(
        "cluster:admin/xpack/security/api_key/create",
        who="elastic",
        change={"op": "create", "object": "apikey", "name": "shipping-reader", "details": {}},
    )
    assert decide(key, RULES[key.kind], [event])["user"] == "elastic"
    role = change("role.created", "payments_writer")
    wrong = {**event, "change": {"op": "put", "object": "role", "name": "other"}}
    assert decide(role, RULES[role.kind], [wrong])["status"] == "not_found"


def test_unnamed_changes_are_matched_by_time_and_say_when_unsure() -> None:
    template = change("index_template.updated", "web")
    rule = RULES[template.kind]
    one = decide(template, rule, [kept("indices:admin/index_template/put", who="dana")])
    assert one["status"] == "found" and one["match"] == "time" and one["user"] == "dana"
    two = decide(
        template,
        rule,
        [
            kept("indices:admin/index_template/put", who="dana"),
            kept("indices:admin/index_template/put", who="gal"),
        ],
    )
    assert two == {"status": "ambiguous", "match": "time", "candidates": ["dana", "gal"]}
    # The REST path, when the audit log has it, names the template.
    named = kept("indices:admin/index_template/put", who="gal", url={"path": "/_index_template/web"})
    assert (
        decide(template, rule, [kept("indices:admin/index_template/put", who="dana"), named])["user"] == "gal"
    )
    # Dynamic mapping updates do not name their index: whoever did one then.
    mapping = change("index.mapping_changed", "orders-v1")
    assert (
        decide(mapping, RULES[mapping.kind], [kept("indices:admin/mapping/auto_put", who="app")])["user"]
        == "app"
    )


def test_rollovers_without_a_person_are_automatic() -> None:
    backing = change("index.created", ".ds-logs-app-prod-2026.11.17-000002")
    assert decide(backing, RULES[backing.kind], []) == {"status": "automatic", "reason": "rollover"}
    first = change("index.created", ".ds-logs-app-prod-2026.11.17-000001")
    assert decide(first, RULES[first.kind], [])["status"] == "not_found"


def test_the_search_window_starts_at_the_previous_collection() -> None:
    assert window_start(change("index.deleted", "x")) == NOW - timedelta(minutes=20)
    since = NOW - timedelta(hours=3)  # the portal was down: the change happened some time after this
    assert window_start(change("index.deleted", "x", since=since)) == since - timedelta(minutes=1)
    long_ago = NOW - timedelta(days=30)
    assert window_start(change("index.deleted", "x", since=long_ago)) == NOW - timedelta(days=7)


# ---------------------------------------------------------------- the explorer
def test_interval_keeps_about_a_hundred_bars() -> None:
    start = datetime(2026, 11, 17, tzinfo=UTC)
    assert explorer.interval_for(start, start + timedelta(hours=1)) == "1m"
    assert explorer.interval_for(start, start + timedelta(days=1)) == "15m"
    assert explorer.interval_for(start, start + timedelta(days=90)) == "1d"


def test_summary_answers_are_read() -> None:
    def n(value: int) -> dict[str, Any]:
        return {"n": {"value": value}}

    outcomes = {"buckets": [{"key": "success", **n(9)}, {"key": "denied", **n(1)}]}
    categories = {"buckets": [{"key": "read", **n(10), "outcomes": outcomes}]}
    data = {
        "aggregations": {
            "outcomes": outcomes,
            "categories": categories,
            "timeline": {
                "buckets": [
                    {"key": 1, "categories": {"buckets": [{"key": "read", **n(10)}]}, "refused": n(1)},
                    {"key": 2, "categories": {"buckets": []}, "refused": n(0)},
                ]
            },
            "principals": {
                "buckets": [
                    {
                        "key": "user:dev-alice",
                        **n(10),
                        "categories": {"buckets": [{"key": "read", **n(10)}]},
                        "outcomes": outcomes,
                        "last": {"value_as_string": "2026-11-17T10:00:00.000Z"},
                        "who": {
                            "hits": {
                                "hits": [{"_source": {"principal": {"name": "dev-alice", "type": "user"}}}]
                            }
                        },
                        "clusters": {"buckets": [{"key": "1"}]},
                        "ips": {"buckets": [{"key": "10.0.0.5"}]},
                    }
                ]
            },
            "targets": {
                "buckets": [
                    {
                        "key": ["1", "alias:orders"],
                        **n(10),
                        "principals": {"value": 1},
                        "categories": {"buckets": []},
                        "refused": n(1),
                    }
                ]
            },
            "patterns": {"names": {"buckets": [{"key": "*", **n(3), "principals": {"value": 2}}]}},
        }
    }
    out = explorer.parse_summary(data)
    assert (out["requests"], out["denied"], out["failed"]) == (10, 1, 0)
    assert out["timeline"] == {"timestamps": [1, 2], "series": {"read": [10, 0]}, "refused": [1, 0]}
    alice = out["principals"][0]
    assert alice["name"] == "dev-alice" and alice["denied"] == 1 and alice["cluster_ids"] == [1]
    assert out["targets"][0]["family_key"] == "alias:orders" and out["patterns"][0]["name"] == "*"


def test_event_pages_continue_where_they_stopped() -> None:
    cursor = explorer.encode_cursor([1700000000000, "i/abc"])
    assert explorer.decode_cursor(cursor) == [1700000000000, "i/abc"]
    assert explorer.decode_cursor("not base64 json") is None
