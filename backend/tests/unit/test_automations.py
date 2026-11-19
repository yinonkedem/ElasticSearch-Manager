"""Automation templates: what an admin may save, how values go into requests (never into their structure),
copying a role for other index patterns, and what a dry run compares."""

import json

import pytest

from esm import automations, i18n
from esm.automations import AutomationSpec, fill, fill_path, parse_values, spec_problems

LIKE_ROLE = automations.BUILTIN["ad-group-like-role"]


def spec(**changes: object) -> AutomationSpec:
    base: dict[str, object] = {
        "name": "Readers",
        "fields": [{"key": "role", "label": "Role", "kind": "name"}],
        "steps": [{"title": "Role {{role}}", "path": "_security/role/{{role}}", "body": {"indices": []}}],
    }
    return AutomationSpec.model_validate(base | changes)


def test_the_built_in_automations_are_valid() -> None:
    for slug, builtin in automations.BUILTIN.items():
        assert spec_problems(builtin) == [], slug


def test_mistakes_in_a_template_are_named() -> None:
    problems = spec_problems(
        spec(
            fields=[{"key": "Role", "label": "x"}, {"key": "a", "label": "x"}, {"key": "a", "label": "y"}],
            steps=[
                {"title": "x", "method": "GET", "path": "_security/role/{{role}}", "body": {}},
                {"title": "x", "path": "https://elsewhere/_bulk"},
                {"title": "x", "kind": "copy_role", "source": "{{a}}"},
            ],
        )
    )
    text = " | ".join(problems)
    assert "Field key Role:" in text and "Field key a is used twice" in text
    assert "Step 1: a GET request has no body" in text and "Step 1: {{role}} is not one of the fields" in text
    assert "Step 2: give the API path" in text and "Step 3: copying a role needs" in text


def test_values_are_checked_by_kind() -> None:
    values, problems = parse_values(
        LIKE_ROLE,
        {"source": "readers", "role": "orders readers", "patterns": "orders-*, orders-*,Bad*", "group": ""},
    )
    assert set(problems) == {"role", "patterns", "group"}
    assert values["patterns"] == ["orders-*", "Bad*"]  # split on commas, repeats removed
    ok, none = parse_values(
        LIKE_ROLE,
        {
            "source": "readers",
            "role": "orders-readers",
            "patterns": "orders-* orders-archive-*",
            "group": "CN=x",
        },
    )
    assert none == {} and ok["patterns"] == ["orders-*", "orders-archive-*"]
    ilm, _ = parse_values(automations.BUILTIN["ilm-delete-after"], {"name": "logs-30d"})
    assert ilm["delete_days"] == 30 and ilm["rollover_size"] == "50gb"  # defaults


def test_values_go_into_the_body_never_into_its_structure() -> None:
    template = {
        "indices": [{"names": ["{{patterns}}", "extra-*"], "privileges": ["read"]}],
        "note": "made for {{role}}",
        "days": "{{days}}",
    }
    tricky = 'x", "privileges": ["all"]}], "y": "'
    filled = fill(template, {"patterns": ["a-*", "b-*"], "role": tricky, "days": 30})
    assert filled["indices"][0]["names"] == ["a-*", "b-*", "extra-*"]  # a list item spreads the list
    assert filled["days"] == 30  # a whole-string placeholder keeps the value's type
    assert filled["note"] == f"made for {tricky}" and filled["indices"][0]["privileges"] == ["read"]
    assert json.loads(json.dumps(filled)) == filled
    assert fill_path("_security/role/{{role}}", {"role": "a/../b c"}) == "_security/role/a%2F..%2Fb%20c"
    assert fill_path("/{{patterns}}/_search", {"patterns": ["a-*", "b-*"]}) == "a-*,b-*/_search"


def test_a_role_is_copied_for_other_patterns() -> None:
    role = {
        "cluster": ["monitor"],
        "indices": [
            {"names": ["sales-*"], "privileges": ["read", "view_index_metadata"]},
            {"names": ["sales-archive-*"], "privileges": ["read"], "field_security": {"grant": ["*"]}},
        ],
        "applications": [{"application": "kibana-.kibana", "privileges": ["read"], "resources": ["*"]}],
        "metadata": {"owner": "dba", "_reserved": True},
        "transient_metadata": {"enabled": True},
    }
    copied = automations.copied_role(role, ["orders-*"], "sales-readers", "ad-group-like-role")
    assert [entry["names"] for entry in copied["indices"]] == [["orders-*"], ["orders-*"]]
    assert copied["indices"][1]["field_security"] == {"grant": ["*"]}
    assert copied["cluster"] == ["monitor"] and copied["applications"] == role["applications"]
    assert "transient_metadata" not in copied
    assert copied["metadata"] == {
        "owner": "dba",
        "managed_by": "esm",
        "automation": "ad-group-like-role",
        "copied_from": "sales-readers",
    }


def test_a_dry_run_compares_only_what_the_request_sets() -> None:
    current = {"enabled": True, "roles": ["r"], "rules": {"field": {"groups": "CN=a"}}, "metadata": {"x": 1}}
    wanted = {"enabled": "true", "roles": ["r"], "rules": {"field": {"groups": "CN=a"}}, "metadata": {}}
    assert automations.differences(current, wanted) == []
    assert automations.differences(current, {**wanted, "roles": ["r", "s"]}) == ["roles"]
    assert automations.differences(None, wanted) == ["(all)"]


@pytest.mark.parametrize("lang", ["en", "he"])
def test_step_titles_keep_their_fields_in_every_language(lang: str) -> None:
    with i18n.using(lang):
        for builtin in automations.BUILTIN.values():
            for step in builtin.steps:
                assert set(automations.PLACEHOLDER.findall(i18n.raw(step.title))) == set(
                    automations.PLACEHOLDER.findall(step.title)
                ), step.title
        title = automations.fill_title(i18n.raw(LIKE_ROLE.steps[1].title), {"group": "CN=x", "role": "r-*"})
    if lang == "he":
        assert f"{i18n.FSI}r-*{i18n.PDI}" in title and title.startswith(i18n.RLM)
    else:
        assert title == "Role mapping: CN=x gets r-*"


def test_secrets_are_hidden_wherever_a_run_is_shown_or_kept() -> None:
    user = spec(
        fields=[
            {"key": "name", "label": "User", "kind": "name"},
            {"key": "password", "label": "Password", "kind": "secret"},
        ],
        steps=[
            {
                "title": "User {{name}} ({{password}})",
                "path": "_security/user/{{name}}",
                "body": {"password": "{{password}}", "roles": ["viewer"], "note": "set to {{password}}"},
            }
        ],
    )
    assert spec_problems(user) == []
    with_default = user.model_copy(
        update={"fields": [*user.fields[:1], user.fields[1].model_copy(update={"default": "x"})]}
    )
    assert any("secret cannot have a default" in p for p in spec_problems(with_default))
    values, problems = parse_values(user, {"name": "dana", "password": " S3cret/pass "})
    assert problems == {} and values["password"] == " S3cret/pass "  # taken exactly as typed
    secrets = automations.secret_values(user, values)
    request = automations.Request(
        1,
        "User dana ( S3cret/pass )",
        "PUT",
        fill_path("x/{{password}}", values),
        fill(user.steps[0].body, values),
    )
    shown = automations.hidden([request], secrets)[0]
    assert "S3cret" not in json.dumps(shown.as_dict())  # in the title, the body, and URL-encoded in the path
    assert shown.body == {
        "password": automations.MASK,
        "roles": ["viewer"],
        "note": f"set to {automations.MASK}",
    }
    assert automations.masked_values(user, values) == {"name": "dana", "password": automations.MASK}
