"""Onboarding requests end to end: a developer asks, the DBA approves, the portal dry runs, applies with an
account entered for that apply only, checks the cluster, and the request becomes set up."""

import base64
import json
import re
from fnmatch import fnmatchcase
from typing import Any

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.config import Settings
from esm.db.models import PortalAudit, Project, ProjectMember, ProvisioningPlan
from esm.es.client import ClusterConnection, ESClient
from esm.onboarding import provision
from esm.onboarding.infer import infer
from esm.onboarding.plan import Step
from esm.onboarding.service import verify_pending
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline

HOSTS = r"https://es-prod-a-0\d:9200/.*"
ADMIN_ACCOUNT = ("es-admin", "admin-pass")
SAMPLE = {
    "@timestamp": "2026-11-17T10:00:00.000Z",
    "message": "order 1234 paid",
    "order": {"id": 1234, "amount": 99.5},
    "client": {"ip": "10.1.2.3"},
}
CUSTOMER = {"customer_id": "c-1", "name": "Dana Levi", "city": "Haifa", "updated": "2026-11-17"}


def basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def _nested(settings: dict[str, Any]) -> dict[str, Any]:
    """Settings the way Elasticsearch returns them: nested, values as strings."""
    out: dict[str, Any] = {}
    for key, value in settings.items():
        level = out
        *parents, leaf = key.split(".")
        for part in parents:
            level = level.setdefault(part, {})
        level[leaf] = [str(v) for v in value] if isinstance(value, list) else str(value)
    return out


def _merge(into: dict[str, Any], properties: dict[str, Any]) -> None:
    for name, node in properties.items():
        if isinstance(node, dict) and node.get("properties") and isinstance(into.get(name), dict):
            into[name].setdefault("properties", {})
            _merge(into[name]["properties"], node["properties"])
        else:
            into[name] = node


def _missing() -> httpx.Response:
    error = {"type": "resource_not_found_exception", "reason": "not found"}
    return httpx.Response(404, json={"error": {"root_cause": [error], **error}, "status": 404})


class FakeCluster:
    """Just enough of Elasticsearch for provisioning: objects kept by path, writes need the admin account."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}
        self.keys: list[dict[str, Any]] = []
        self.writes: list[str] = []
        self.mappings: dict[str, dict[str, Any]] = {}  # data stream or index -> the properties of its indices

    def _template_fields(self, name: str) -> dict[str, Any]:
        """The fields a new index (or data stream) gets from the index template that matches its name."""
        out: dict[str, Any] = {}
        for path, body in self.objects.items():
            if path.startswith("/_index_template/") and any(
                fnmatchcase(name, p) for p in body.get("index_patterns", [])
            ):
                for part in body.get("composed_of", []):
                    stored = self.objects.get(f"/_component_template/{part}", {})
                    _merge(
                        out, ((stored.get("template") or {}).get("mappings") or {}).get("properties") or {}
                    )
                _merge(out, ((body.get("template") or {}).get("mappings") or {}).get("properties") or {})
        return out

    def _target(self, name: str) -> str | None:
        if name in self.mappings:
            return name
        for path, body in self.objects.items():  # an alias: the index behind it
            if name in (body.get("aliases") or {}) and path.strip("/") in self.mappings:
                return path.strip("/")
        return None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content) if request.content else None
        if path == "/_security/user/_has_privileges":  # only the admin account may change things
            allowed = request.headers.get("authorization") == basic(*ADMIN_ACCOUNT)
            index: dict[str, dict[str, bool]] = {}
            for entry in body.get("index", []):
                for name in entry["names"]:
                    index.setdefault(name, {}).update({p: allowed for p in entry["privileges"]})
            cluster = {p: allowed for p in body.get("cluster", [])}
            return httpx.Response(
                200, json={"has_all_requested": allowed, "cluster": cluster, "index": index}
            )
        if path == "/_security/_query/api_key":  # a read: the portal's own account may
            project = next(
                (
                    f["term"]["metadata.project"]
                    for f in body["query"]["bool"]["filter"]
                    if "metadata.project" in f.get("term", {})
                ),
                None,
            )
            found = [k for k in self.keys if not k["invalidated"] and k["metadata"].get("project") == project]
            return httpx.Response(200, json={"api_keys": found, "total": len(found), "count": len(found)})
        if method == "DELETE":
            if request.headers.get("authorization") != basic(*ADMIN_ACCOUNT):
                return httpx.Response(403, json={"error": {"type": "security_exception", "reason": "denied"}})
            self.writes.append(f"DELETE {path}")
            if path == "/_security/api_key":
                for key in self.keys:
                    if key["id"] in body["ids"]:
                        key["invalidated"] = True
                return httpx.Response(200, json={"invalidated_api_keys": body["ids"]})
            if self.objects.pop(path, None) is None:
                return httpx.Response(404, json={"found": False})
            return httpx.Response(200, json={"found": True})
        if method in ("PUT", "POST"):
            if request.headers.get("authorization") != basic(*ADMIN_ACCOUNT):
                return httpx.Response(403, json={"error": {"type": "security_exception", "reason": "denied"}})
            self.writes.append(f"{method} {path}")
            if path.endswith("/_mapping"):
                target = self._target(path.split("/")[1])
                if target is None:
                    return _missing()
                _merge(self.mappings[target], body.get("properties") or {})
                return httpx.Response(200, json={"acknowledged": True})
            if path == "/_security/api_key":
                key = {"id": f"k{len(self.keys) + 1}", "name": body["name"], "metadata": body["metadata"]}
                self.keys.append({**key, "invalidated": False})
                return httpx.Response(
                    200, json={**key, "api_key": "s3cret-key", "encoded": "ZW5jb2RlZC1rZXk="}
                )
            self.objects[path] = body or {}
            name = path.rsplit("/", 1)[1]
            if path.startswith("/_data_stream/") or (path.count("/") == 1 and not path.startswith("/_")):
                self.mappings[name] = self._template_fields(name)  # a new data stream or index
            return httpx.Response(200, json={"acknowledged": True})
        return self._get(request, path)

    def _get(self, request: httpx.Request, path: str) -> httpx.Response:
        if path.endswith("/_mapping"):
            target = self._target(path.split("/")[1])
            if target is None:
                return _missing()
            return httpx.Response(
                200, json={f"{target}-000001": {"mappings": {"properties": self.mappings[target]}}}
            )
        if path == "/_security/_authenticate":  # every account of the fake signs in; writes need the admin
            return httpx.Response(200, json={"username": "someone"})
        if path == "/_security/api_key":
            name = request.url.params.get("name")
            return httpx.Response(200, json={"api_keys": [k for k in self.keys if k["name"] == name]})
        if path == "/_index_template":
            templates = [
                {"name": "logs", "index_template": {"index_patterns": ["logs-*-*"], "priority": 100}}
            ]
            templates += [
                {"name": p.rsplit("/", 1)[1], "index_template": b}
                for p, b in self.objects.items()
                if p.startswith("/_index_template/")
            ]
            return httpx.Response(200, json={"index_templates": templates})
        if path.startswith("/_resolve/index/"):
            return httpx.Response(200, json={"indices": [], "aliases": [], "data_streams": []})
        if path.endswith("/_alias"):
            index = path.split("/")[1]
            stored = self.objects.get(f"/{index}")
            return httpx.Response(200, json={index: stored}) if stored is not None else _missing()
        stored = self.objects.get(path)
        name = path.rsplit("/", 1)[1]
        if stored is None:
            return httpx.Response(404, json={}) if path.startswith("/_security/") else _missing()
        if path.startswith("/_ilm/policy/"):
            return httpx.Response(200, json={name: {"version": 1, "policy": stored["policy"]}})
        if path.startswith("/_component_template/"):
            template = {**stored["template"]}
            if "settings" in template:
                template["settings"] = _nested(template["settings"])
            item = {"name": name, "component_template": {**stored, "template": template}}
            return httpx.Response(200, json={"component_templates": [item]})
        if path.startswith("/_index_template/"):
            body = {**stored}
            if "data_stream" in body:
                body["data_stream"] = {"hidden": False, "allow_custom_routing": False}
            return httpx.Response(200, json={"index_templates": [{"name": name, "index_template": body}]})
        if path.startswith("/_data_stream/"):
            template = next(
                p.rsplit("/", 1)[1]
                for p, b in self.objects.items()
                if p.startswith("/_index_template/") and name in b.get("index_patterns", [])
            )
            return httpx.Response(200, json={"data_streams": [{"name": name, "template": template}]})
        return httpx.Response(200, json={name: stored})


def request_form(**changes: Any) -> dict[str, Any]:
    form: dict[str, Any] = {
        "project": {
            "slug": "orders",
            "name": "Orders",
            "team": "Checkout",
            "contacts": [{"role": "lead", "name": "Dana Levi", "email": "dana@example.local"}],
            "directory_groups": ["CN=ES-Orders,OU=Groups,DC=example,DC=local"],
        },
        "datasets": [
            {
                "name": "events",
                "use_case": "logs",
                "sample": json.dumps(SAMPLE),
                "fields": [f.model_dump() for f in infer(SAMPLE, "logs")],
                "docs_per_day": 2_000_000,
                "retention_days": 14,
            },
            {
                "name": "customers",
                "use_case": "entity",
                "updates": True,
                "schema_stability": "fixed",
                "sample": json.dumps(CUSTOMER),
                "fields": [f.model_dump() for f in infer(CUSTOMER, "entity")],
                "total_docs": 500_000,
            },
        ],
        "access": {"writer_key": True, "reader_key": True, "kibana": True},
    }
    form.update(changes)
    return form


async def test_a_request_goes_from_draft_to_set_up(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    dana = await make_user("dana", roles=("developer",))
    await make_user("eli", roles=("developer",))
    await make_user("vera", roles=("viewer",))

    # A developer starts a draft; it cannot be sent before it is complete.
    dev = {"X-CSRF-Token": await login("dana")}
    draft = {"title": "Orders service", "form": request_form(datasets=[])}
    created = await client.post("/api/requests", json=draft, headers=dev)
    assert created.status_code == 201, created.text
    req = created.json()
    assert re.fullmatch(r"REQ-\d{4}-0001", req["number"]) and req["status"] == "draft"
    assert "At least one dataset" in req["missing"] and req["can_edit"]
    rid = req["id"]
    refused = await client.post(f"/api/requests/{rid}/transition", json={"action": "submit"}, headers=dev)
    assert refused.status_code == 422
    filled = {"title": "Orders service", "form": request_form()}
    assert (await client.put(f"/api/requests/{rid}", json=filled, headers=dev)).json()["missing"] == []
    preview = (await client.post(f"/api/requests/{rid}/recommendation", json={}, headers=dev)).json()
    assert [s["name"] for s in preview["setups"]] == ["logs-orders.events-prod", "orders-customers"]
    assert preview["fits"] == []  # the cluster ranking is for the DBA team
    sent = await client.post(f"/api/requests/{rid}/transition", json={"action": "submit"}, headers=dev)
    assert sent.json()["status"] == "submitted"

    # Another developer does not see it; a viewer sees it but cannot comment.
    await login("eli")
    assert (await client.get(f"/api/requests/{rid}")).status_code == 404
    viewer = {"X-CSRF-Token": await login("vera")}
    assert (await client.get(f"/api/requests/{rid}")).status_code == 200
    comment = await client.post(f"/api/requests/{rid}/comments", json={"body": "hi"}, headers=viewer)
    assert comment.status_code == 403

    # The DBA reviews: clusters ranked by capacity, then approves on one with a longer retention.
    admin = {"X-CSRF-Token": await login("admin1")}
    assert (await client.get("/api/requests/counts")).json()["to_review"] == 1
    review = await client.post(
        f"/api/requests/{rid}/transition", json={"action": "start_review"}, headers=admin
    )
    assert review.json()["status"] == "in_review"
    rec = (await client.post(f"/api/requests/{rid}/recommendation", json={}, headers=admin)).json()
    assert rec["fits"][0]["cluster_id"] == cluster_id and rec["setups"][0]["index_mode"] == "logsdb"
    overrides = {"datasets": {"events": {"retention_days": 30}}, "key_expiration_days": 90}
    approved = await client.post(
        f"/api/requests/{rid}/approve",
        json={"target_cluster_id": cluster_id, "overrides": overrides, "comment": "30 days, per policy"},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "approved" and body["plan"]["status"] == "planned"
    kinds = [s["kind"] for s in body["plan"]["steps"]]
    assert kinds.count("api_key") == 2 and "role_mapping" in kinds
    async with app.state.sessionmaker() as db:
        project = await db.scalar(select(Project).where(Project.slug == "orders"))
        assert project is not None and project.directory_groups == [
            "CN=ES-Orders,OU=Groups,DC=example,DC=local"
        ]
        owner = await db.get(ProjectMember, (project.id, dana))
        assert owner is not None and owner.role == "owner"

    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        dry = (await client.post(f"/api/requests/{rid}/plan/dry-run", headers=admin)).json()
        assert dry["conflicts"] == 0 and {s["action"] for s in dry["steps"]} == {"create"}
        assert fake.writes == []  # the dry run only reads

        wrong = {"username": "esm-monitor", "password": "secret-pass"}
        denied = await client.post(f"/api/requests/{rid}/plan/apply", json=wrong, headers=admin)
        assert denied.status_code == 409 and "cluster: manage_ilm" in denied.json()["detail"]
        assert fake.writes == []

        account = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
        applied = await client.post(f"/api/requests/{rid}/plan/apply", json=account, headers=admin)
        assert applied.status_code == 200, applied.text
        result = applied.json()
        assert [k["name"] for k in result["keys"]] == ["orders-writer", "orders-reader"]
        assert result["keys"][0]["encoded"] == "ZW5jb2RlZC1rZXk="
        assert result["plan"]["status"] == "verified"
        assert all(s["verified"] for s in result["plan"]["steps"])
        assert fake.writes[0] == "PUT /_ilm/policy/orders.events-lifecycle"
        lifecycle = fake.objects["/_ilm/policy/orders.events-lifecycle"]["policy"]
        assert lifecycle["phases"]["delete"]["min_age"] == "30d"

        again = (await client.post(f"/api/requests/{rid}/plan/dry-run", headers=admin)).json()
        assert {s["action"] for s in again["steps"]} == {"unchanged", "exists"}

    done = (await client.get(f"/api/requests/{rid}")).json()
    assert done["status"] == "active"
    assert [a["to_status"] for a in done["activity"] if a["kind"] == "status"] == [
        "submitted",
        "in_review",
        "approved",
        "provisioning",
        "active",
    ]
    async with app.state.sessionmaker() as db:
        audit = (await db.scalars(select(PortalAudit).where(PortalAudit.action == "request.apply"))).one()
        assert audit.details["account"] == ADMIN_ACCOUNT[0]
        stored = json.dumps(audit.details)
        assert "s3cret" not in stored and "ZW5j" not in stored and ADMIN_ACCOUNT[1] not in stored

    # The team gets its guide; the DBA can still export the plan as a script.
    await login("dana")
    sections = (await client.get(f"/api/requests/{rid}/guide")).json()
    assert sections[0]["title"] == "Your setup"
    assert any("logs-orders.events-prod/_bulk" in c["text"] for s in sections for c in s["code"])
    await login("admin1")
    script = await client.post(f"/api/requests/{rid}/plan/script", json={"format": "curl"}, headers=admin)
    assert script.status_code == 403  # the CSRF token of the earlier session is gone
    admin = {"X-CSRF-Token": await login("admin1")}
    script = await client.post(f"/api/requests/{rid}/plan/script", json={"format": "curl"}, headers=admin)
    assert script.json()["filename"].endswith(".sh") and "#!/usr/bin/env bash" in script.json()["content"]


async def test_conflicts_stop_the_apply_and_changes_go_back_to_the_team(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    await make_user("dana", roles=("developer",))
    dev = {"X-CSRF-Token": await login("dana")}
    rid = (
        await client.post("/api/requests", json={"title": "Orders", "form": request_form()}, headers=dev)
    ).json()["id"]
    await client.post(f"/api/requests/{rid}/transition", json={"action": "submit"}, headers=dev)

    admin = {"X-CSRF-Token": await login("admin1")}
    why = await client.post(
        f"/api/requests/{rid}/transition", json={"action": "request_changes"}, headers=admin
    )
    assert why.status_code == 422  # sending back needs a reason
    back = await client.post(
        f"/api/requests/{rid}/transition",
        json={"action": "request_changes", "comment": "Retention over 30 days needs a manager's approval"},
        headers=admin,
    )
    assert back.json()["status"] == "changes_requested"

    dev = {"X-CSRF-Token": await login("dana")}
    assert (await client.get("/api/requests/counts")).json()["waiting_on_me"] == 1
    await client.post(f"/api/requests/{rid}/comments", json={"body": "14 days is enough"}, headers=dev)
    resent = await client.post(f"/api/requests/{rid}/transition", json={"action": "submit"}, headers=dev)
    assert resent.json()["status"] == "submitted"

    admin = {"X-CSRF-Token": await login("admin1")}
    approve = {"target_cluster_id": cluster_id}
    assert (await client.post(f"/api/requests/{rid}/approve", json=approve, headers=admin)).status_code == 200
    fake = FakeCluster()
    fake.objects["/_security/role/orders-writer"] = {"cluster": ["all"], "indices": [], "metadata": {}}
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        dry = (await client.post(f"/api/requests/{rid}/plan/dry-run", headers=admin)).json()
        conflict = next(s for s in dry["steps"] if s["key"] == "role:orders-writer")
        assert conflict["action"] == "conflict" and "not ES Manager" in conflict["reason"]
        account = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
        blocked = await client.post(f"/api/requests/{rid}/plan/apply", json=account, headers=admin)
        assert blocked.status_code == 409 and "conflicts" in blocked.json()["detail"]
        assert fake.writes == []


async def test_a_script_run_by_the_dba_is_found_by_the_background_check(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, settings: Settings
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    form = request_form(access={"writer_key": True, "reader_key": False, "kibana": False})
    rid = (
        await client.post("/api/requests", json={"title": "Orders", "form": form}, headers=headers)
    ).json()["id"]
    await client.post(f"/api/requests/{rid}/transition", json={"action": "submit"}, headers=headers)
    await client.post(f"/api/requests/{rid}/approve", json={"target_cluster_id": cluster_id}, headers=headers)

    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        script = await client.post(
            f"/api/requests/{rid}/plan/script", json={"format": "devtools"}, headers=headers
        )
        assert "PUT _index_template/orders.events" in script.json()["content"]
        assert (await client.get(f"/api/requests/{rid}")).json()["status"] == "provisioning"
        assert await verify_pending(app.state.sessionmaker, settings) == 0  # nothing on the cluster yet

        # The DBA runs the script: the same calls, with their own account.
        async with app.state.sessionmaker() as db:
            plan_row = (await db.scalars(select(ProvisioningPlan))).one()
            steps = [Step.from_dict(s) for s in plan_row.steps]
        conn = ClusterConnection(
            hosts=("https://es-prod-a-01:9200",), username=ADMIN_ACCOUNT[0], password=ADMIN_ACCOUNT[1]
        )
        async with ESClient(conn) as es:
            results, keys = await provision.apply(es, steps, {})
        assert {r["status"] for r in results} == {"done"} and len(keys) == 1

        assert await verify_pending(app.state.sessionmaker, settings) == 1
    done = (await client.get(f"/api/requests/{rid}")).json()
    assert done["status"] == "active" and done["plan"]["status"] == "verified"
    assert done["activity"][-1]["username"] is None  # marked set up by the portal itself
