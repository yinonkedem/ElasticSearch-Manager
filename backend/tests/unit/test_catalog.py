"""Catalog logic against real answers from the dev clusters (8.19 and 9.5)."""

import pytest

from esm.catalog import families, inventory, mappings
from esm.catalog.classify import content_profile, parse_data_stream_name
from tests.fixtures import es_fixture


def derive(cluster: str) -> dict[str, families.Family]:
    """index name -> family, the way the collector computes it."""
    versions = es_fixture(cluster, "index_versions")
    settings = es_fixture(cluster, "settings")
    data_streams = es_fixture(cluster, "data_streams")
    hidden = {name for name, s in settings.items() if inventory.is_hidden(s["settings"])}
    refs = inventory.index_refs(
        versions,
        inventory.data_stream_membership(data_streams),
        inventory.aliases_by_index(es_fixture(cluster, "cat_aliases")),
        hidden,
    )
    templates = inventory.template_refs(
        es_fixture(cluster, "index_templates"), es_fixture(cluster, "legacy_templates")
    )
    by_uuid = families.derive(refs, templates, inventory.data_stream_refs(data_streams))
    return {ref.name: by_uuid[ref.uuid] for ref in refs}


def test_families_on_prod_a() -> None:
    fams = derive("prod-a")
    by_name = {}
    for index, fam in fams.items():
        by_name.setdefault(fam.name, (fam.kind, []))[1].append(index)

    assert by_name["logs-payments.api-prod"][0] == "data_stream"
    assert by_name["metrics-iot.sensors-prod"][0] == "data_stream"
    assert by_name["logs-elasticsearch.audit-default"][0] == "data_stream"
    assert by_name["catalog-products"] == ("alias", ["catalog-products-v1"])
    kind, legacy = by_name["app-legacy-*"]
    assert kind == "template"
    # Daily indices relative to the day the seed ran (more appear when it runs again on later days).
    assert len(legacy) >= 9
    assert all(name.startswith("app-legacy-20") for name in legacy)
    # Hidden built-in streams (ILM history, deprecation logs) are grouped as system, not shown as user data.
    assert all(fam.kind == "system" for name, fam in fams.items() if name.startswith(".ds-ilm-history"))


def test_families_on_other_clusters() -> None:
    prod_b = derive("prod-b")
    assert prod_b["orders-prod"].kind == "standalone"
    assert prod_b["catalog-products-v1"].name == "catalog-products"
    dev = derive("dev")
    assert dev["broken-ilm-000001"].kind == "rollover"  # rollover-style name, but no alias
    assert dev["broken-ilm-000001"].name == "broken-ilm-*"
    assert dev["user-profiles"].kind == "standalone"


def test_template_rules() -> None:
    catch_all = families.TemplateRef("everything", ("*",), 1)
    specific = families.TemplateRef("app", ("app-*",), 10)
    stream = families.TemplateRef("logs", ("logs-*-*",), 100, data_stream=True)
    assert families.governing_template("app-1", [catch_all, specific]) == (specific, "app-*")
    assert families.governing_template("zzz", [catch_all]) is None
    assert families.governing_template("logs-a-b", [stream]) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("app-2026.11.12", ("dated", "app-*")),
        ("app-20261112", ("dated", "app-*")),
        ("app_2026-11", ("dated", "app-*")),
        ("orders-000003", ("rollover", "orders-*")),
        ("plain-index", ("standalone", "plain-index")),
    ],
)
def test_name_heuristics(name: str, expected: tuple[str, str]) -> None:
    fam = families.derive([families.IndexRef(name, "u1")], [], [])["u1"]
    assert (fam.kind, fam.name) == expected


@pytest.mark.parametrize(
    ("cluster", "index", "expected"),
    [
        ("prod-a", "catalog-products-v1", "search"),
        ("prod-a", "app-legacy-*", "logs"),
        ("prod-b", "orders-prod", "entity"),
        ("prod-b", "kb-articles", "vector"),
        ("prod-b", "tiny-shards", "events"),
        ("dev", "events-dynamic", "metrics"),
        ("dev", "user-profiles", "entity"),
        ("dev", "broken-ilm-000001", "unknown"),
    ],
)
def test_content_profiles(cluster: str, index: str, expected: str) -> None:
    all_mappings = es_fixture(cluster, "mappings")
    name = next(
        n for n in sorted(all_mappings) if n == index or (index.endswith("*") and n.startswith(index[:-1]))
    )
    fields = mappings.flatten(all_mappings[name]["mappings"])
    assert content_profile(fields) == expected


def test_data_stream_profiles_use_mode_and_type() -> None:
    all_mappings = es_fixture("prod-a", "mappings")
    for prefix, mode, expected in (
        (".ds-logs-payments", "logsdb", "logs"),
        (".ds-metrics-iot", "time_series", "metrics"),
    ):
        name = next(n for n in all_mappings if n.startswith(prefix))
        ds = parse_data_stream_name(name.removeprefix(".ds-").rsplit("-", 2)[0])
        assert ds is not None
        assert content_profile(mappings.flatten(all_mappings[name]["mappings"]), mode, ds.type) == expected


def test_data_stream_names() -> None:
    parsed = parse_data_stream_name("logs-nginx.access-prod")
    assert parsed is not None and (parsed.type, parsed.dataset, parsed.namespace) == (
        "logs",
        "nginx.access",
        "prod",
    )
    assert parse_data_stream_name("my-custom-stream-name") is None
    assert parse_data_stream_name(".logs-elasticsearch.deprecation-default") is not None


def test_mapping_conflict_in_legacy_family() -> None:
    all_mappings = es_fixture("prod-a", "mappings")
    legacy = {n: m["mappings"] for n, m in all_mappings.items() if n.startswith("app-legacy-")}
    conflicts = mappings.type_conflicts(legacy)
    assert set(conflicts) == {"status"}
    assert set(conflicts["status"]) == {"long", "text"}


def test_mapping_diff_and_hash() -> None:
    all_mappings = es_fixture("prod-a", "mappings")
    legacy = sorted(n for n in all_mappings if n.startswith("app-legacy-"))
    old, new = all_mappings[legacy[0]]["mappings"], all_mappings[legacy[-1]]["mappings"]
    change = mappings.diff(old, new)
    assert [(o.path, o.type, n.type) for o, n in change.retyped] == [("status", "long", "text")]
    assert [f.path for f in change.added] == ["status.keyword"]
    assert "status long→text" in change.summary()
    # Key order does not change the hash; content does.
    reordered = dict(reversed(list(old.items())))
    assert mappings.mapping_hash(reordered) == mappings.mapping_hash(old)
    assert mappings.mapping_hash(old) != mappings.mapping_hash(new)


def test_field_count_is_close_to_elasticsearch_limit_accounting() -> None:
    wide = es_fixture("dev", "mappings")["events-dynamic"]["mappings"]
    assert 850 <= mappings.field_count(wide) <= 860


def test_ilm_retry_loops_count_as_errors() -> None:
    from esm.ingest.indices import lifecycle_state

    error_step = {
        "policy": "p",
        "step": "ERROR",
        "failed_step": "check-rollover-ready",
        "is_auto_retryable_error": True,
        "failed_step_retry_count": 622,
        "step_info": {"reason": "rollover alias is not defined"},
    }
    retrying = {
        "policy": "p",
        "step": "check-rollover-ready",
        "is_auto_retryable_error": True,
        "failed_step_retry_count": 622,
    }
    _, error = lifecycle_state(error_step, None, None)
    assert error == "rollover alias is not defined (retried 622 times)"
    # Between retries the reason disappears: keep the last known one instead of reporting "healthy".
    _, error = lifecycle_state(retrying, None, "rollover alias is not defined (retried 621 times)")
    assert error == "rollover alias is not defined (retried 622 times)"
    # A single automatic retry is normal and not an error.
    _, error = lifecycle_state({**retrying, "failed_step_retry_count": 1}, None, None)
    assert error is None
    assert lifecycle_state({"policy": "p", "step": "complete"}, None, None)[1] is None
    assert lifecycle_state(None, {"managed_by_lifecycle": True, "error": "boom"}, None)[1] == "boom"
