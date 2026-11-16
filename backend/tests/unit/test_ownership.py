"""Who owns an index pattern, who could, and a project's credentials, on real roles and keys from prod-a."""

from typing import Any

from esm import ownership
from esm.db.models import EsObject
from tests.fixtures import es_fixture

PAYMENTS = ownership.ProjectRef(1, "payments", frozenset({"payments", "pay"}))
ORDERS = ownership.ProjectRef(2, "orders", frozenset({"orders"}))
PROJECTS = ownership.by_name([PAYMENTS, ORDERS])


def objects(cluster: str = "prod-a") -> list[EsObject]:
    out = []
    for kind, call in (("role", "roles"), ("user", "users")):
        for name, body in es_fixture(cluster, call).items():
            meta = body.get("metadata") or {}
            out.append(
                EsObject(cluster_id=1, kind=kind, name=name, body=body, builtin=bool(meta.get("_reserved")))
            )
    for key in es_fixture(cluster, "api_keys"):
        out.append(EsObject(cluster_id=1, kind="api_key", name=key["id"], body=key, builtin=False))
    return out


def resolve(**overrides: Any) -> ownership.Owner | None:
    args: dict[str, Any] = {
        "cluster_id": 1,
        "names": ["orders-prod"],
        "meta_value": None,
        "meta_source": None,
        "assigned": None,
        "projects": PROJECTS,
        "rules": [],
    }
    return ownership.resolve(**(args | overrides))


def test_meta_project_reads_project_then_team() -> None:
    assert ownership.meta_project({"managed_by": "esm", "project": "payments"}) == "payments"
    assert ownership.meta_project({"team": " orders "}) == "orders"
    assert ownership.meta_project({"project": ""}) is None and ownership.meta_project(None) is None


def test_an_assignment_beats_meta_and_meta_beats_rules() -> None:
    rule = ownership.RuleRef(7, ORDERS.id, "orders-*", None, 100)
    assert resolve(rules=[rule]) == ownership.Owner(ORDERS.id, "rule", "rule orders-*")
    by_meta = resolve(rules=[rule], meta_value="Pay", meta_source="index template")  # aliases count too
    assert by_meta == ownership.Owner(PAYMENTS.id, "meta", "_meta of its index template")
    assert resolve(rules=[rule], meta_value="payments", assigned=ORDERS.id).source == "assigned"
    assert resolve(meta_value="nobody") is None  # _meta naming a project that does not exist


def test_rules_by_priority_then_specificity_and_cluster() -> None:
    broad = ownership.RuleRef(1, ORDERS.id, "o*", None, 100)
    narrow = ownership.RuleRef(2, PAYMENTS.id, "orders-prod*", None, 100)
    elsewhere = ownership.RuleRef(3, PAYMENTS.id, "orders-*", 99, 500)
    rules = ownership.ordered([broad, narrow, elsewhere])
    assert rules[0] is elsewhere  # highest priority first...
    assert resolve(rules=rules).detail == "rule orders-prod*"  # ...but on another cluster; then the narrower


def test_role_access() -> None:
    writer = {"indices": [{"names": ["logs-payments.*"], "privileges": ["create_doc", "auto_configure"]}]}
    reader = {"indices": [{"names": ["catalog-*"], "privileges": ["read", "view_index_metadata"]}]}
    everything = {"indices": [{"names": ["*"], "privileges": ["all"]}]}
    assert ownership.role_access(writer, ["logs-payments.api-prod"]) == "write"
    assert ownership.role_access(reader, ["catalog-products-v1"]) == "read"
    assert ownership.role_access(reader, ["orders-prod"]) is None
    assert ownership.role_access(everything, ["orders-prod"]) is None  # catch-all grants say nothing


def test_suggestions_for_an_unowned_pattern() -> None:
    names = ["logs-payments.api-prod", ".ds-logs-payments.api-prod-2026.11.12-000001"]
    suggestions = ownership.suggest(
        names=names, meta_value=None, meta_source=None, roles=objects(), projects=PROJECTS
    )
    best = suggestions[0]
    assert (best.project_id, best.project) == (PAYMENTS.id, "payments")
    assert "role payments_writer may write to it" in best.reasons  # its metadata says project: payments
    assert 'its name contains "payments"' in best.reasons
    assert not any(s.project == "orders" for s in suggestions)

    new = ownership.suggest(
        names=["kb-articles"],
        meta_value="knowledge",
        meta_source="index template",
        roles=[],
        projects=PROJECTS,
    )
    assert (new[0].project_id, new[0].project) == (None, "knowledge")  # create it


def test_project_credentials() -> None:
    owned = {1: ["logs-payments.api-prod", ".ds-logs-payments.api-prod-2026.11.12-000001"]}
    found = {(c.kind, c.name): c for c in ownership.credentials(PAYMENTS, owned, objects())}
    assert found[("role", "payments_writer")].access == "write"
    assert found[("role", "payments_reader")].access == "read"
    assert found[("user", "dev-alice")].access == "write"  # holds payments_writer
    key = next(c for (kind, _), c in found.items() if kind == "api_key")
    assert key.name == "payments-ingest" and key.via == "its metadata names the project"
    assert key.access == "write"  # created by dev-alice without role descriptors: her access
    assert not any(
        name in ("esm_monitor", "catalog_reader", "svc-orders", "orders-sync") for _, name in found
    )
