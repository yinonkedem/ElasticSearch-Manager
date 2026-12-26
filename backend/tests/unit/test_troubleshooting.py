"""The rules behind the Troubleshooting page (a node down, allocation left off, a busy CPU), and which
built-in automation fixes which finding, with its fields from what the scans found."""

from datetime import timedelta

import esm.advisor.rules  # noqa: F401 - registers the rules
from esm.advisor.engine import english
from esm.advisor.rule import RULES, Finding
from esm.automations import BUILTIN, spec_problems
from esm.troubleshooting import TOPICS, apply_for, server_for
from tests.unit.test_advisor import NOW, facts, node, obj


def run(key: str, the_facts: object) -> list[Finding]:
    return list(RULES[key].check(the_facts, RULES[key].defaults))


def test_a_node_that_left_is_named_with_its_server() -> None:
    gone = node("es-03")
    gone.host, gone.ip, gone.left_at = "es-03.example.local", "10.0.0.3", NOW - timedelta(hours=2)
    found = run("nodes.missing", facts(left_nodes=[gone]))
    assert [(f.object_kind, f.severity) for f in found] == [("node", "critical")]
    assert english(found[0].title) == "Prod A: node es-03 is not in the cluster"
    assert "es-03.example.local" in english(found[0].detail)
    assert server_for(found[0]) == {"node": "es-03", "host": "es-03.example.local", "ip": "10.0.0.3"}


def test_the_health_check_counts_fewer_nodes_than_the_last_scan_saw() -> None:
    short = facts()
    short.summary = {"health": {"nodes": 2, "known_nodes": 3}}
    found = run("nodes.missing", short)
    assert english(found[0].title) == "Prod A: 1 of 3 nodes are not in the cluster"
    assert server_for(found[0]) is None  # which node: only a Nodes scan can tell
    ok = facts()
    ok.summary = {"health": {"nodes": 3, "known_nodes": 3}}
    assert run("nodes.missing", ok) == []


def test_allocation_left_off_after_a_restart() -> None:
    settings = obj(
        "cluster_settings", "cluster", {"persistent": {"cluster.routing.allocation.enable": "primaries"}}
    )
    the_facts = facts()
    the_facts.objects["cluster_settings"] = [settings]
    found = run("cluster.allocation_off", the_facts)
    assert english(found[0].title) == "Prod A: shard allocation is limited to primaries"
    assert '"cluster.routing.allocation.enable": null' in english(found[0].fix, code=True)
    assert apply_for(found[0]).automation == "enable-allocation"  # type: ignore[union-attr]
    settings.body = {"persistent": {"cluster.routing.allocation.enable": "all"}}
    assert run("cluster.allocation_off", the_facts) == []


def test_a_busy_cpu_points_to_hot_threads() -> None:
    found = run("nodes.cpu", facts(nodes=[node("n1", cpu_pct=97, load_1m=12.0), node("n2", cpu_pct=30)]))
    assert [english(f.title) for f in found] == ["n1: CPU 97%"]
    assert "GET _nodes/n1/hot_threads" in english(found[0].fix, code=True)


def test_each_fix_gets_its_fields_from_the_finding() -> None:
    blocked = Finding(
        "resilience.read_only",
        1,
        "cluster",
        "prod-a",
        "t",
        "d",
        "critical",
        evidence={"indices": {"logs-1": ["read_only_allow_delete"], "kept": ["write"]}},
    )
    assert vars(apply_for(blocked)) == {"automation": "remove-disk-block", "values": {"indices": "logs-1"}}
    by_hand = Finding(
        "resilience.read_only",
        1,
        "cluster",
        "prod-a",
        "t",
        "d",
        "warning",
        evidence={"indices": {"kept": ["write"]}},
    )
    assert apply_for(by_hand) is None  # a block set on purpose is not the disk's: nothing to apply
    retries = Finding(
        "cluster.health",
        1,
        "cluster",
        "prod-a",
        "t",
        "d",
        "warning",
        evidence={"reasons": ["ALLOCATION_FAILED"]},
    )
    assert apply_for(retries).automation == "retry-failed-shards"  # type: ignore[union-attr]
    replicas = Finding(
        "cluster.health", 1, "cluster", "prod-a", "t", "d", "warning", evidence={"reasons": ["NODE_LEFT"]}
    )
    assert apply_for(replicas) is None
    policy = Finding("snapshots.failing", 1, "object", "slm_policy:nightly", "t", "d", "critical")
    assert apply_for(policy).values == {"policy": "nightly"}  # type: ignore[union-attr]


def test_every_topic_names_known_rules_and_every_fix_is_a_valid_automation() -> None:
    for topic, (rules, _scan) in TOPICS.items():
        assert rules and all(key in RULES for key in rules), topic
    for slug in (
        "remove-disk-block",
        "retry-failed-shards",
        "enable-allocation",
        "retry-lifecycle",
        "clear-fielddata",
        "cancel-task",
        "run-snapshot-policy",
    ):
        assert spec_problems(BUILTIN[slug]) == [], slug
