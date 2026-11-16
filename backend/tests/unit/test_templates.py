"""Template composition, dynamic templates and field origins: synthetic cases and real dev-cluster answers."""

from typing import Any

from esm.catalog import mappings, templates
from tests.fixtures import es_fixture


def fields(mapping: dict[str, Any]) -> list[mappings.Field]:
    return mappings.flatten(mapping)


def newest(cluster: str, prefix: str) -> tuple[str, dict[str, Any]]:
    """The newest index (by name) starting with prefix, and its mapping."""
    found = es_fixture(cluster, "mappings")
    name = max(n for n in found if n.startswith(prefix))
    return name, found[name]["mappings"]


def test_diff_reports_setting_changes() -> None:
    old = {"properties": {"name": {"type": "keyword", "ignore_above": 256}, "n": {"type": "long"}}}
    new = {"properties": {"name": {"type": "keyword", "ignore_above": 512}, "n": {"type": "long"}}}
    change = mappings.diff(old, new)
    assert not change.empty
    assert change.as_dict()["changed"] == [
        {"path": "name", "type": "keyword", "settings": {"ignore_above": {"from": 256, "to": 512}}}
    ]
    assert "1 field(s) with other settings: name" in change.summary()


def test_components_merge_in_order_and_objects_merge_field_by_field() -> None:
    components = {
        "base": {
            "template": {
                "mappings": {"properties": {"http": {"properties": {"method": {"type": "keyword"}}}}}
            }
        },
        "extra": {
            "template": {
                "mappings": {
                    "properties": {
                        "http": {"properties": {"status": {"type": "long"}}},
                        "msg": {"type": "text"},
                    },
                    "dynamic_templates": [
                        {"labels": {"path_match": "labels.*", "mapping": {"type": "keyword"}}}
                    ],
                }
            }
        },
    }
    body = {
        "composed_of": ["base", "extra", "logs@custom"],
        "template": {"mappings": {"properties": {"msg": {"type": "match_only_text"}}}},
    }
    resolved = templates.resolve("app", "index_template", body, components)
    assert resolved.components == ["base", "extra"]
    assert resolved.missing_components == ["logs@custom"]
    props = resolved.mapping["properties"]
    assert props["http"]["properties"] == {"method": {"type": "keyword"}, "status": {"type": "long"}}
    assert props["msg"] == {"type": "match_only_text"}  # the template's own definition wins
    assert [next(iter(d)) for d in resolved.mapping["dynamic_templates"]] == ["labels"]


def test_same_named_dynamic_templates_are_replaced() -> None:
    first = {"dynamic_templates": [{"a": {"match": "x"}}, {"b": {"match": "y"}}]}
    second = {"dynamic_templates": [{"a": {"match": "z"}}, {"c": {"match": "w"}}]}
    merged = templates.merge_mappings(first, second)["dynamic_templates"]
    assert merged == [{"a": {"match": "z"}}, {"b": {"match": "y"}}, {"c": {"match": "w"}}]


def test_dynamic_rules_match_like_elasticsearch() -> None:
    mapping = {
        "dynamic_templates": [
            {"ids": {"match": "*_id", "match_mapping_type": "string", "mapping": {"type": "keyword"}}},
            {"ips": {"match": "*_ip", "match_mapping_type": "string", "mapping": {"type": "ip"}}},
            {"labels": {"path_match": ["labels.*", "tags.*"], "mapping": {"type": "keyword"}}},
            {"no_tmp": {"match": "^tmp_.*", "match_pattern": "regex", "unmatch": "tmp_keep", "mapping": {}}},
        ]
    }
    rules = templates.dynamic_rules(mapping)
    by_name = {r.name: r for r in rules}
    assert by_name["ids"].matches("user.account_id", "keyword")
    assert not by_name["ids"].matches("user.account_id", "long")  # a number, not a string
    assert by_name["ips"].matches("client_ip", "ip")  # the resulting type shows the rule applied
    assert by_name["labels"].matches("tags.env", "keyword")
    assert not by_name["labels"].matches("env", "keyword")
    assert by_name["no_tmp"].matches("tmp_1", "long")
    assert not by_name["no_tmp"].matches("tmp_keep", "long")


def test_field_origins() -> None:
    template = {
        "properties": {"@timestamp": {"type": "date"}, "message": {"type": "text"}},
        "dynamic_templates": [{"labels": {"path_match": "labels.*", "mapping": {"type": "keyword"}}}],
    }
    index = {
        "properties": {
            "@timestamp": {"type": "date"},
            "message": {"type": "match_only_text"},
            "labels": {"properties": {"team": {"type": "keyword"}}},
            "status": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
            "host": {"properties": {"name": {"type": "keyword"}}},
        }
    }
    result = templates.compare(fields(index), template, templates.implicit_fields("logsdb", data_stream=True))
    assert result.origins == {
        "@timestamp": "template",
        "message": "template",
        "labels": "dynamic",
        "labels.team": "dynamic_template:labels",
        "status": "dynamic",
        "status.keyword": "dynamic",  # comes with its parent
        "host": "elasticsearch",  # logsdb maps host.name by itself
        "host.name": "elasticsearch",
    }
    assert result.differs == [
        {"path": "message", "template": "text", "index": "match_only_text", "settings": {}}
    ]
    assert result.missing == []
    assert result.summary()["dynamic"] == 3


def test_template_changed_after_the_index_was_created() -> None:
    template = {"properties": {"a": {"type": "keyword", "ignore_above": 1024}, "b": {"type": "long"}}}
    index = {"properties": {"a": {"type": "keyword", "ignore_above": 256}}}
    result = templates.compare(fields(index), template)
    assert [f.path for f in result.missing] == ["b"]
    assert result.differs == [
        {
            "path": "a",
            "template": "keyword",
            "index": "keyword",
            "settings": {"ignore_above": {"from": 1024, "to": 256}},
        }
    ]


def test_legacy_template_type_wrapper() -> None:
    body = {"mappings": {"_doc": {"properties": {"a": {"type": "keyword"}}}}}
    assert templates.resolve("old", "legacy_template", body, {}).mapping == {
        "properties": {"a": {"type": "keyword"}}
    }
    assert templates.unwrap({"dynamic": "strict"}) == {"dynamic": "strict"}


def test_real_template_with_components() -> None:
    body = es_fixture("prod-a", "index_templates")["payments-logs"]
    resolved = templates.resolve(
        "payments-logs", "index_template", body, es_fixture("prod-a", "component_templates")
    )
    assert resolved.components == ["payments-logs@mappings", "payments-logs@settings"]
    assert resolved.mapping["properties"]["http"]["properties"]["response"]["properties"]["status_code"] == {
        "type": "long"
    }
    name, mapping = newest("prod-a", ".ds-logs-payments.api-prod-")
    result = templates.compare(fields(mapping), resolved.mapping, templates.implicit_fields("logsdb", True))
    # dynamic: false in the template, so nothing was added by dynamic mapping
    assert result.summary()["dynamic"] == 0, (name, result.fields_by_origin("dynamic"))
    assert result.missing == []


def test_real_drift_on_legacy_daily_indices() -> None:
    body = es_fixture("prod-a", "index_templates")["app-legacy"]
    resolved = templates.resolve("app-legacy", "index_template", body, {})
    _, mapping = newest("prod-a", "app-legacy-")
    result = templates.compare(fields(mapping), resolved.mapping)
    assert result.fields_by_origin("template") == ["@timestamp", "message"]
    # host.name and status were never in the template: dynamic mapping added them (with .keyword multi-fields)
    assert {"host", "host.name", "status"} <= set(result.fields_by_origin("dynamic"))
