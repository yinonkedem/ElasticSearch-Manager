"""The index report shared by ES Manager and the standalone tool: the naming rule (system -> pattern ->
indices), data streams, owners, the low disk watermark, and the self-contained page."""

import ast
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from esm.reports import es_index_report as report

GB = 1024**3
NOW = datetime(2026, 11, 22, 10, 0, tzinfo=UTC)


def row(index: str, **extra: Any) -> dict[str, Any]:
    return {
        "index": index,
        "health": "green",
        "status": "open",
        "pri": 1,
        "rep": 1,
        "docs.count": 10,
        "store.size": 2000,
        "pri.store.size": 1000,
        "creation.date": int(NOW.timestamp() * 1000),
        **extra,
    }


def build(rows: list[dict[str, Any]], **options: Any) -> dict[str, Any]:
    return report.build_report(
        rows, {"cluster_name": "prod-a", "es_version": "8.19.3"}, None, now=NOW, **options
    )


def by_pattern(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {g["pattern"]: g for g in payload["groups"]}


def test_the_naming_rule_groups_indices_by_system_and_subsystem() -> None:
    names = ["aaa_xxx_2024.01.01", "aaa_xxx-eu", "aaa_xxx01", "bbb-yyy-000001", "bbb-yyy", "ccc-2024.01.01"]
    groups = by_pattern(build([row(n) for n in names]))
    assert set(groups) == {"aaa_xxx*", "bbb-yyy*", "ccc-*"}
    assert (groups["aaa_xxx*"]["system"], groups["aaa_xxx*"]["subsystem"]) == ("aaa", "xxx")
    assert groups["aaa_xxx*"]["index_count"] == 3 and groups["ccc-*"]["subsystem"] == "-"
    assert groups["ccc-*"]["granularity"] == "daily" and groups["bbb-yyy*"]["granularity"] == "rollover"


def test_a_data_stream_is_one_pattern_and_elastic_names_take_the_dataset_as_system() -> None:
    rows = [
        row(
            ".ds-logs-orders.events-prod-2026.11.01-000001",
            data_stream="logs-orders.events-prod",
            internal=False,
        ),
        row(
            ".ds-logs-orders.events-prod-2026.11.15-000002",
            data_stream="logs-orders.events-prod",
            internal=False,
        ),
        row(".ds-esm-cluster-metrics-2026.11.20-000001", data_stream="esm-cluster-metrics", internal=False),
        row(".ds-ilm-history-7-2026.11.01-000001", data_stream="ilm-history-7", internal=True),
        row(".ds-orphan-2026.11.01-000001"),  # a backing index whose data stream is unknown: internal
        row("orders-customers-v1"),
    ]
    payload = build(rows)
    groups = by_pattern(payload)
    stream = groups["logs-orders.events-prod"]
    assert (stream["system"], stream["subsystem"], stream["granularity"]) == (
        "orders",
        "events",
        "data stream",
    )
    assert stream["index_count"] == 2
    assert (groups["esm-cluster-metrics"]["system"], groups["esm-cluster-metrics"]["subsystem"]) == (
        "esm",
        "cluster",
    )
    assert "ilm-history-7" not in groups and not any(p.startswith(".ds") for p in groups)
    # The project's data stream and its search index are one system.
    orders = next(s for s in payload["systems"] if s["system"] == "orders")
    assert set(orders["patterns"]) == {"logs-orders.events-prod", "orders-customers*"}
    assert "ilm-history-7" in by_pattern(build(rows, include_system=True))


def test_data_streams_are_read_from_their_api() -> None:
    streams = report.streams_of(
        {
            "data_streams": [
                {
                    "name": "logs-app.web-default",
                    "hidden": False,
                    "indices": [{"index_name": ".ds-logs-app.web-1"}],
                },
                {
                    "name": ".logs-deprecation",
                    "hidden": True,
                    "indices": [{"index_name": ".ds-.logs-deprecation-1"}],
                },
            ]
        }
    )
    rows: list[dict[str, Any]] = [
        {"index": ".ds-logs-app.web-1"},
        {"index": ".ds-.logs-deprecation-1"},
        {"index": "plain"},
    ]
    report.attach_streams(rows, streams)
    assert rows[0]["data_stream"] == "logs-app.web-default" and rows[0]["internal"] is False
    assert rows[1]["internal"] is True and "data_stream" not in rows[2]


def test_forced_patterns_win_and_owners_add_up_by_system() -> None:
    payments = {"id": 3, "name": "Payments"}
    rows = [
        row("aaa_legacy_2024.01.01", owner=payments),
        row("aaa_legacy_2024.02.01"),
        row("aaa_xxx-eu", owner=payments),
    ]
    groups = by_pattern(build(rows, patterns=["aaa_legacy*"]))
    assert set(groups) == {"aaa_legacy*", "aaa_xxx*"}
    legacy = groups["aaa_legacy*"]
    assert legacy["owners"] == [payments] and legacy["unowned"] == 1
    payload = build(rows)
    assert payload["meta"]["projects"] is True
    assert payload["systems"][0]["owners"] == [payments] and payload["systems"][0]["unowned"] == 1


def test_the_low_watermark_follows_the_cluster_settings() -> None:
    assert report.parse_watermark("85%") == ("ratio", 0.85)
    assert report.parse_watermark("0.9") == ("ratio", 0.9)
    assert report.parse_watermark("500gb") == ("bytes", 500.0 * GB)
    assert report.parse_watermark("500") is None and report.parse_watermark("lots") is None

    default_8 = report.low_watermark([{}, {}, {}], "8.19.3")
    assert default_8 == {"kind": "ratio", "value": 0.85, "headroom": 200 * GB, "explicit": False}
    assert report.low_watermark(None, "7.17.9")["headroom"] is None
    explicit = report.low_watermark([{}, {report.DISK + "watermark.low": "90%"}, {}], "9.1.0")
    assert (explicit["value"], explicit["headroom"]) == (0.9, None)
    transient = report.low_watermark(
        [{report.DISK + "watermark.low": "80%"}, {report.DISK + "watermark.low": "90%"}, {}], "9.1.0"
    )
    assert transient["value"] == 0.8
    assert report.low_watermark([{}, {report.DISK + "watermark.low": "100gb"}, {}])["kind"] == "bytes"
    assert report.low_watermark([{}, {report.DISK + "threshold_enabled": "false"}, {}])["kind"] == "off"
    turned_off = report.low_watermark([{}, {}, {report.DISK + "watermark.low.max_headroom": "-1"}], "8.19.0")
    assert turned_off["headroom"] is None

    # A large disk keeps at most 200 GB free; a small one 15%.
    assert report.watermark_limit(10_000 * GB, default_8) == 9_800 * GB
    assert report.watermark_limit(500 * GB, default_8) == int(500 * GB * 0.85)
    assert report.watermark_limit(500 * GB, {"kind": "bytes", "value": 100.0 * GB}) == 400 * GB


def test_the_cluster_part_uses_each_nodes_watermark_and_the_measured_growth() -> None:
    nodes = [
        {
            "node": "a",
            "host": "h1",
            "ip": "",
            "shards": 10,
            "indices_bytes": 0,
            "used_bytes": 300 * GB,
            "avail_bytes": 200 * GB,
            "total_bytes": 500 * GB,
        },
        {
            "node": "b",
            "host": "h2",
            "ip": "",
            "shards": 10,
            "indices_bytes": 0,
            "used_bytes": 480 * GB,
            "avail_bytes": 20 * GB,
            "total_bytes": 500 * GB,
        },
    ]
    raw = {
        "health": {"status": "green", "unassigned_shards": 0},
        "nodes": nodes,
        "settings": None,
        "warnings": [],
    }
    payload = report.build_report(
        [row("app-1")],
        {"cluster_name": "c", "es_version": "8.19.0"},
        raw,
        now=NOW,
        growth=(10.0 * GB, "measured", 30),
    )
    cluster = payload["cluster"]
    limit = int(500 * GB * 0.85)
    assert cluster["headroom_bytes"] == limit - 300 * GB  # node b is past its watermark: it adds nothing
    assert cluster["disk_nodes"][0]["node"] == "b" and cluster["disk_nodes"][0]["limit_pct"] == 85.0
    assert cluster["runway_days"] == round((limit - 300 * GB) / (10 * GB))
    assert cluster["watermark"] == {
        "kind": "ratio",
        "pct": 85.0,
        "free_bytes": None,
        "headroom_bytes": 200 * GB,
        "explicit": False,
    }


def test_an_empty_cluster_still_has_a_report_when_asked() -> None:
    payload = build([], allow_empty=True)
    assert payload["groups"] == [] and payload["totals"]["index_count"] == 0
    assert payload["timeline"]["months"] == []


def test_the_page_is_self_contained_escaped_and_translatable() -> None:
    payload = build([row("app-1")])
    payload["meta"]["cluster_name"] = "</script><b>x"
    page = report.render_html(payload)
    assert '<html lang="en" dir="ltr">' in page and "</script><b>" not in page.split("<script")[1]
    assert "https://" not in page.replace(payload["meta"].get("source", ""), "")  # nothing loads from outside
    hebrew = report.render_html(payload, {report.TITLE: "מלאי: {name}"}, lang="he")
    assert (
        '<html lang="he" dir="rtl">' in hebrew and "<title>מלאי: &lt;/script&gt;&lt;b&gt;x</title>" in hebrew
    )


def test_the_list_of_page_texts_matches_the_page() -> None:
    page = report.HTML_TEMPLATE
    found = set()
    for rx in (
        r'data-l[pa]?="([^"]+)"',
        r'\bL\("((?:[^"\\]|\\.)*)"\)',
        r'\bF\("((?:[^"\\]|\\.)*)"',
        r'\bl:"((?:[^"\\]|\\.)*)"',
    ):
        found |= {json.loads('"' + m.group(1) + '"') for m in re.finditer(rx, page)}
    assert found == set(report.PAGE_STRINGS)
    assert report.TITLE in found


def test_the_tool_needs_only_the_standard_library_and_an_old_python() -> None:
    source = Path(report.__file__).read_text()
    tree = ast.parse(source, feature_version=(3, 7))  # the oldest grammar the parser checks
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(node.module or "")])
    }
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    assert "datetime.UTC" not in source and "removeprefix" not in source


def test_the_tool_runs_on_its_own_from_a_saved_file(tmp_path: Path) -> None:
    saved = tmp_path / "indices.json"
    saved.write_text(json.dumps([row("orders-2026.11.01"), row("orders-2026.11.02"), row(".kibana_1")]))
    done = subprocess.run(  # noqa: S603 - this file, with the tests' own Python
        [
            sys.executable,
            "-I",
            report.__file__,
            "--from-file",
            str(saved),
            "--output-dir",
            str(tmp_path),
            "--name",
            "out",
            "--csv",
            "--quiet",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    page = (tmp_path / "out.html").read_text()
    assert "Index inventory: from file" in page and "orders-*" in page and ".kibana_1" not in page
    assert (tmp_path / "out.csv").read_text().splitlines()[0].endswith("projects,store_human,avg_index_human")


def test_a_year_without_data_between_older_and_newer_indices_is_a_quiet_year() -> None:
    # The original script stopped with "min() iterable argument is empty" on such a gap.
    years = build([row("app-2024.01.01"), row("app-2026.11.01")])["timeline"]["years"]
    assert [(y["period"], y["index_count"], y["partial"]) for y in years] == [
        ("2024", 1, False),
        ("2025", 0, False),
        ("2026", 1, True),
    ]
