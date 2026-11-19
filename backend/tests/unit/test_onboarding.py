"""Onboarding: inferring fields from a sample, sizing, the recommended setup, and the provisioning plan."""

import json
import shutil
import subprocess
from dataclasses import replace
from typing import Any

import pytest

from esm import i18n
from esm.onboarding import plan, provision
from esm.onboarding.form import Access, Dataset, FieldSpec, ProjectSpec, RequestForm, field_conflicts, missing
from esm.onboarding.infer import infer, sample_size
from esm.onboarding.recommend import ClusterFacts, DatasetOverrides, Overrides, capacity_fit, recommend
from esm.onboarding.sizing import size

SAMPLE = {
    "@timestamp": "2026-11-17T10:00:00.000Z",
    "message": "order 1234 paid by card",
    "order": {"id": 1234, "amount": 99.5, "currency": "ILS", "paid": True},
    "customer": {"ip": "10.1.2.3", "location": {"lat": 32.8, "lon": 35.0}},
    "tags": ["web", "mobile"],
}
NEW = ClusterFacts(1, "new", (9, 1, 0), "trial", 3, False, 1000.0, 5000, "prod")
OLD_PLATINUM = ClusterFacts(2, "old", (8, 10, 0), "platinum", 1, False, 50.0, 900, "prod")


def dataset(**values: Any) -> Dataset:
    base: dict[str, Any] = {
        "name": "events",
        "use_case": "logs",
        "sample": json.dumps(SAMPLE),
        "fields": infer(SAMPLE, "logs"),
        "gb_per_day": 10,
        "retention_days": 30,
    }
    return Dataset(**(base | values))


def form(*datasets: Dataset, **access: Any) -> RequestForm:
    return RequestForm(
        project=ProjectSpec(slug="orders", name="Orders", contacts=[{"name": "Dana"}]),
        datasets=list(datasets) or [dataset()],
        access=Access(**access),
    )


# ------------------------------------------------------------------ inference and the form
def test_fields_are_inferred_from_one_sample() -> None:
    fields = {f.path: f for f in infer(SAMPLE, "logs")}
    assert fields["@timestamp"].type == "date"
    assert (fields["message"].type, fields["message"].use) == ("match_only_text", "search")
    assert fields["order"].type == "object"
    assert fields["order.id"].type == "keyword"  # numbers named like ids are exact values, not amounts
    assert fields["order.amount"].type == "double" and fields["order.paid"].type == "boolean"
    assert fields["customer.ip"].type == "ip" and fields["customer.location"].type == "geo_point"
    assert fields["tags"].type == "keyword"
    assert "customer.location.lat" not in fields
    vectors = infer({"embedding": [0.1] * 8}, "vector")
    assert vectors[0].type == "dense_vector" and vectors[0].dims == 8
    labels = {f.path: f for f in infer({"host": "a", "cpu": 0.5, "pod_id": "x"}, "metrics")}
    assert labels["host"].dimension and not labels["pod_id"].dimension and not labels["cpu"].dimension
    assert sample_size({"a": 1}) == len('{"a":1}')


def test_missing_answers_block_submitting() -> None:
    empty = RequestForm()
    assert "Project name" in missing(empty) and "At least one dataset" in missing(empty)
    assert missing(form()) == []
    metrics = dataset(name="cpu", use_case="metrics", fields=[FieldSpec(path="cpu", type="double")])
    assert any("dimensions" in m for m in missing(form(metrics)))
    lookup = dataset(name="customers", use_case="entity", gb_per_day=None)
    assert any("in total" in m for m in missing(form(lookup)))
    clash = [FieldSpec(path="a", type="keyword"), FieldSpec(path="a.b", type="keyword")]
    assert field_conflicts(clash) == ["a.b is under a, which is a keyword field, not an object"]
    with pytest.raises(ValueError, match="its own name"):
        RequestForm(datasets=[dataset(), dataset()])


# ------------------------------------------------------------------ sizing
def test_logs_are_sized_for_logsdb_with_rollover() -> None:
    sizing = size(dataset(), "logsdb", replicas=1, hot_nodes=3, synthetic_source=True)
    assert sizing.storage_factor == 0.4 and sizing.primary_gb_per_day == 4.0
    assert (sizing.rollover_max_age, sizing.rollover_max_primary_size) == ("1d", "50gb")
    # 31 days kept (deletion counts from rollover) with 20% growth, a replica, and disks 75% full at most.
    assert sizing.primary_gb == round(4 * 31 * 1.2, 1) and sizing.disk_gb == round(4 * 31 * 1.2 * 2 / 0.75, 1)
    assert sizing.primaries == 1 and sizing.shards == 31 * 2
    stored = size(dataset(), "logsdb", replicas=1, hot_nodes=3, synthetic_source=False)
    assert stored.storage_factor == 0.75 and stored.disk_gb > sizing.disk_gb
    small = size(dataset(gb_per_day=0.05), "logsdb", replicas=0, hot_nodes=1)
    assert small.rollover_max_age == "30d"
    busy = size(dataset(gb_per_day=500, peak_docs_per_second=90_000), "standard", replicas=1, hot_nodes=4)
    assert busy.primaries == 4  # by volume and by rate, at most one per hot node


def test_other_data_is_sized_by_its_total() -> None:
    lookup = dataset(name="customers", use_case="entity", gb_per_day=None, total_gb=200, growth_pct=0)
    sizing = size(lookup, "standard", replicas=1, hot_nodes=3)
    assert sizing.rollover_max_age is None and sizing.primary_gb == 220.0
    assert sizing.primaries == 8 and sizing.shards == 16  # 30 GB shards at most


# ------------------------------------------------------------------ recommendation
def test_logs_become_a_logsdb_data_stream() -> None:
    setup = recommend("orders", dataset(), request_number="REQ-1", facts=NEW)
    assert setup.kind == "data_stream" and setup.name == "logs-orders.events-prod"
    assert setup.template == "orders.events" and setup.patterns == ["logs-orders.events-prod"]
    assert setup.index_mode == "logsdb" and setup.settings["index.mode"] == "logsdb"
    assert setup.settings["index.lifecycle.name"] == "orders.events-lifecycle"
    assert setup.settings["index.number_of_replicas"] == 1
    assert setup.lifecycle is not None and setup.lifecycle["phases"]["delete"]["min_age"] == "30d"
    props = setup.mapping["properties"]
    assert setup.mapping["_meta"] == {"managed_by": "esm", "project": "orders", "request_id": "REQ-1"}
    assert setup.mapping["dynamic"] == "true" and setup.mapping["dynamic_templates"]
    assert props["@timestamp"] == {"type": "date"}
    assert props["order"]["properties"]["id"] == {"type": "keyword", "ignore_above": 1024}
    assert props["customer"]["properties"]["location"] == {"type": "geo_point"}
    assert setup.pipeline is None


def test_the_cluster_decides_the_mode_and_its_notes() -> None:
    old = recommend("orders", dataset(), request_number="R", facts=OLD_PLATINUM)
    assert old.index_mode == "standard" and old.settings["index.codec"] == "best_compression"
    assert any("8.17" in n for n in old.notes)
    assert old.settings["index.number_of_replicas"] == 0  # one data node: a replica could never be placed
    platinum = ClusterFacts(3, "p", (9, 0, 0), "platinum", 3, False, 100.0, 900, "prod")
    stored = recommend("orders", dataset(), request_number="R", facts=platinum)
    assert stored.index_mode == "logsdb" and any("Enterprise" in n for n in stored.notes)


def test_metrics_with_dimensions_become_a_time_series_data_stream() -> None:
    fields = [
        FieldSpec(path="@timestamp", type="date"),
        FieldSpec(path="host.name", type="keyword", dimension=True),
        FieldSpec(path="cpu.pct", type="double"),
    ]
    metrics = dataset(name="hosts", use_case="metrics", fields=fields, sample=None)
    setup = recommend("ops", metrics, request_number="R", facts=replace(NEW, environment="dev"))
    assert setup.name == "metrics-ops.hosts-dev" and setup.index_mode == "time_series"
    assert setup.settings["index.routing_path"] == ["host.name"]
    host = setup.mapping["properties"]["host"]["properties"]["name"]
    assert host == {"type": "keyword", "time_series_dimension": True}
    assert setup.mapping["properties"]["cpu"]["properties"]["pct"]["time_series_metric"] == "gauge"
    assert any("2 hours" in n for n in setup.notes)


def test_updates_by_id_get_an_index_behind_an_alias() -> None:
    customers = dataset(name="customers", use_case="entity", updates=True, total_docs=1_000_000)
    setup = recommend("orders", customers, request_number="R", facts=NEW)
    assert setup.kind == "index" and setup.name == "orders-customers"
    assert setup.first_index == "orders-customers-v1" and setup.patterns == ["orders-customers-v*"]
    assert setup.lifecycle is None and "index.lifecycle.name" not in setup.settings


def test_a_different_time_field_gets_a_pipeline() -> None:
    sample = {"ts": 1_731_830_400_000, "message": "x"}
    logs = dataset(sample=json.dumps(sample), fields=infer(sample, "logs"), timestamp_field="ts")
    setup = recommend("orders", logs, request_number="R", facts=NEW)
    assert setup.pipeline_name == "orders.events@pipeline"
    assert setup.settings["index.default_pipeline"] == "orders.events@pipeline"
    assert setup.pipeline is not None
    date = setup.pipeline["processors"][0]["date"]
    assert date == {"field": "ts", "target_field": "@timestamp", "formats": ["UNIX_MS"]}


def test_dba_overrides_win_unless_impossible() -> None:
    over = DatasetOverrides(
        replicas=2, primaries=3, retention_days=90, index_mode="time_series", dynamic="strict"
    )
    setup = recommend("orders", dataset(), request_number="R", facts=NEW, overrides=over)
    assert setup.settings["index.number_of_replicas"] == 2 and setup.settings["index.number_of_shards"] == 3
    assert setup.lifecycle is not None and setup.lifecycle["phases"]["delete"]["min_age"] == "90d"
    assert setup.index_mode == "standard" and any("kept standard" in n for n in setup.notes)
    assert setup.mapping["dynamic"] == "strict"


def test_display_only_fields_are_not_indexed() -> None:
    fields = [FieldSpec(path="note", type="keyword", use="display")]
    standard = recommend("o", dataset(fields=fields), request_number="R", facts=OLD_PLATINUM)
    assert standard.mapping["properties"]["note"] == {
        "type": "keyword",
        "ignore_above": 1024,
        "index": False,
        "doc_values": False,
    }
    logsdb = recommend("o", dataset(fields=fields), request_number="R", facts=NEW)
    assert "doc_values" not in logsdb.mapping["properties"]["note"]  # synthetic _source needs them


def test_capacity_fit_ranks_clusters() -> None:
    setup = recommend("orders", dataset(), request_number="R", facts=NEW)
    assert capacity_fit(NEW, [setup]).level == "good"
    full = capacity_fit(OLD_PLATINUM, [setup])
    assert full.level == "full" and "watermark" in full.reasons[0]


# ------------------------------------------------------------------ the plan
def steps_for(**access: Any) -> list[plan.Step]:
    customers = dataset(name="customers", use_case="entity", updates=True, total_docs=1000)
    request = form(dataset(), customers, **access)
    setups = [recommend("orders", d, request_number="REQ-7", facts=NEW) for d in request.datasets]
    return plan.build_steps(request, setups, Overrides(), "REQ-7", ["CN=ES-Orders,DC=example,DC=local"])


def test_the_plan_creates_everything_in_order() -> None:
    steps = steps_for(reader_key=True)
    assert [s.key for s in steps] == [
        "lifecycle:orders.events-lifecycle",
        "component_template:orders.events@settings",
        "component_template:orders.events@mappings",
        "index_template:orders.events",
        "data_stream:logs-orders.events-prod",
        "component_template:orders.customers@settings",
        "component_template:orders.customers@mappings",
        "index_template:orders.customers",
        "index:orders-customers-v1",
        "role:orders-writer",
        "role:orders-reader",
        "role_mapping:orders-readers",
        "api_key:orders-writer",
        "api_key:orders-reader",
    ]
    by_key = {s.key: s for s in steps}
    template = by_key["index_template:orders.events"].body or {}
    assert template["data_stream"] == {} and template["priority"] == 500
    assert template["composed_of"] == ["orders.events@mappings", "orders.events@settings"]
    assert by_key["index:orders-customers-v1"].body == {
        "aliases": {"orders-customers": {"is_write_index": True}}
    }
    writer = by_key["role:orders-writer"].body or {}
    assert writer["indices"] == [
        {"names": ["logs-orders.events-prod"], "privileges": ["auto_configure", "create_doc"]},
        {
            "names": ["orders-customers", "orders-customers-v*"],
            "privileges": ["read", "view_index_metadata", "write"],
        },
    ]
    assert writer["metadata"]["request_ids"] == ["REQ-7"]
    key = by_key["api_key:orders-writer"].body or {}
    assert key["expiration"] == "365d" and key["metadata"]["request_id"] == "REQ-7"
    assert key["role_descriptors"]["orders-writer"]["indices"] == writer["indices"]
    mapping = by_key["role_mapping:orders-readers"].body or {}
    assert mapping["rules"] == {"any": [{"field": {"groups": "CN=ES-Orders,DC=example,DC=local"}}]}


def test_settings_as_elasticsearch_returns_them_compare_unchanged() -> None:
    step = next(s for s in steps_for() if s.key == "component_template:orders.events@settings")
    settings = (step.body or {})["template"]["settings"]
    nested: dict[str, Any] = {"index": {}}
    for key, value in settings.items():
        nested["index"][key.removeprefix("index.")] = value if isinstance(value, list) else str(value)
    returned = {"template": {"settings": nested}, "_meta": (step.body or {})["_meta"]}
    assert provision.compare(step, returned, "orders", "REQ-7")["action"] == "unchanged"
    other = {"template": {"settings": {}}, "_meta": {"managed_by": "esm", "project": "billing"}}
    assert provision.compare(step, other, "orders", "REQ-7")["action"] == "conflict"
    foreign = {"template": {"settings": {}}}
    assert "not ES Manager" in str(i18n.render(provision.compare(step, foreign, "orders", "REQ-7")["reason"]))


def test_a_project_role_keeps_earlier_requests_names() -> None:
    step = next(s for s in steps_for() if s.key == "role:orders-writer")
    earlier = {
        "cluster": [],
        "indices": [{"names": ["logs-orders.audit-prod"], "privileges": ["create_doc", "auto_configure"]}],
        "metadata": {"managed_by": "esm", "project": "orders", "request_ids": ["REQ-3"]},
    }
    check = provision.compare(step, earlier, "orders", "REQ-7")
    assert check["action"] == "update"
    merged = check["body"]
    assert merged["indices"][0]["names"] == ["logs-orders.audit-prod", "logs-orders.events-prod"]
    assert merged["metadata"]["request_ids"] == ["REQ-3", "REQ-7"]
    assert plan.covers_role(merged, step.body or {})
    assert provision.compare(step, merged, "orders", "REQ-7")["action"] == "unchanged"


def test_existing_data_streams_and_keys_are_not_created_again() -> None:
    steps = {s.key: s for s in steps_for()}
    stream = steps["data_stream:logs-orders.events-prod"]
    built_in = provision.compare(stream, {"template": "logs"}, "orders", "REQ-7", "orders.events")
    assert built_in["action"] == "exists" and "_rollover" in str(i18n.render(built_in["reason"]))
    key = steps["api_key:orders-writer"]
    mine = [{"id": "k1", "metadata": {"request_id": "REQ-7"}}]
    assert provision.compare(key, mine, "orders", "REQ-7")["action"] == "exists"
    assert provision.compare(key, [{"id": "k0", "metadata": {}}], "orders", "REQ-7")["action"] == "create"


def test_index_patterns_match_like_elasticsearch() -> None:
    assert plan.simple_match("logs-*-*", "logs-orders.events-prod")
    assert not plan.simple_match("logs-*", "metrics-x")
    assert plan.simple_match("a.b", "a.b") and not plan.simple_match("a.b", "aXb")


def test_scripts_hold_every_step() -> None:
    steps = steps_for()
    devtools = plan.devtools_script(steps, {}, ["REQ-7"])
    assert "PUT _ilm/policy/orders.events-lifecycle\n{" in devtools
    assert "POST _security/api_key" in devtools
    curl = plan.curl_script(steps, {}, ["REQ-7"])
    assert curl.count("<<'ESM_JSON'") == len([s for s in steps if s.body is not None])
    assert 'exists "/_data_stream/logs-orders.events-prod"' in curl
    bash = shutil.which("bash")
    if bash:
        # Syntax check only (bash -n runs nothing) of the script made above.
        checked = subprocess.run([bash, "-n"], input=curl, text=True, capture_output=True, check=False)  # noqa: S603
        assert checked.returncode == 0, checked.stderr
