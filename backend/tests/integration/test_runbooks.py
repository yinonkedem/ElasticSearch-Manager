"""Runbooks: admins only; a .zip is checked before it is applied; a new import makes versions and keeps what
left the repository as removed; the variables' values are kept per portal, never passwords."""

import base64

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import PortalAudit, Runbook
from tests.conftest import Login, MakeUser
from tests.unit.test_runbooks import DEPLOY, ENV, PUSH, UPGRADE, make_zip


def upload(files: dict[str, str | bytes], dry_run: bool) -> dict[str, object]:
    return {
        "name": "elasticsearch-main.zip",
        "data": base64.b64encode(make_zip(files)).decode(),
        "dry_run": dry_run,
    }


REPO: dict[str, str | bytes] = {
    "k8s/01-deploy.md": DEPLOY,
    "k8s/03-upgrade.md": UPGRADE.replace("topic: Upgrade", "topic: Upgrade\nplatform: kubernetes"),
    "rhel-vms/03-upgrade.md": UPGRADE,
    "k8s/scripts/push-images.sh": PUSH,
    "k8s/scripts/env.example.sh": ENV,
}


async def test_import_read_and_fill_in(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("admin1")
    await make_user("vera", roles=("viewer",))
    viewer = {"X-CSRF-Token": await login("vera")}
    assert (await client.get("/api/runbooks", headers=viewer)).status_code == 403
    assert (
        await client.post("/api/runbooks/import", json=upload(REPO, True), headers=viewer)
    ).status_code == 403
    admin = {"X-CSRF-Token": await login("admin1")}

    # Checked first: nothing is kept.
    preview = await client.post("/api/runbooks/import", json=upload(REPO, True), headers=admin)
    assert preview.status_code == 200, preview.text
    assert preview.json()["applied"] is False
    assert {c["path"]: c["change"] for c in preview.json()["runbooks"]} == dict.fromkeys(
        ["k8s/01-deploy.md", "k8s/03-upgrade.md", "rhel-vms/03-upgrade.md"], "new"
    )
    assert (await client.get("/api/runbooks", headers=admin)).json()["runbooks"] == []

    applied = await client.post("/api/runbooks/import", json=upload(REPO, False), headers=admin)
    assert applied.status_code == 200 and applied.json()["applied"] is True
    library = (await client.get("/api/runbooks", headers=admin)).json()
    slugs = {r["path"]: r["slug"] for r in library["runbooks"]}
    assert slugs == {
        "k8s/01-deploy.md": "01-deploy",
        "k8s/03-upgrade.md": "k8s-03-upgrade",
        "rhel-vms/03-upgrade.md": "rhel-vms-03-upgrade",
    }
    assert next(r["topic"] for r in library["runbooks"]) == "Deploy a cluster"  # order 1 first
    files = {f["path"]: f["id"] for f in library["files"]}
    assert set(files) == {"k8s/scripts/push-images.sh", "k8s/scripts/env.example.sh"}
    assert library["uses"]["01-deploy"] == [files["k8s/scripts/push-images.sh"]]
    assert next(f["summary"] for f in library["files"] if f["path"].endswith("push-images.sh")) == (
        "load every image archive and push it."
    )

    deploy = (await client.get("/api/runbooks/01-deploy", headers=admin)).json()
    assert (
        deploy["links"]["scripts/push-images.sh"] == f"/runbooks/files/{files['k8s/scripts/push-images.sh']}"
    )
    assert deploy["links"]["03-upgrade.md#step-2"] == "/runbooks/k8s-03-upgrade#step-2"
    assert "nothing.md" not in deploy["links"]
    assert deploy["variables"] == ["HARBOR", "AD_BIND_DN", "ES_IP", "ES_NS", "HARBOR_PW"]
    assert [f["path"] for f in deploy["files"]] == ["k8s/scripts/push-images.sh"]

    script = (
        await client.get(f"/api/runbooks/files/{files['k8s/scripts/push-images.sh']}", headers=admin)
    ).json()
    assert (script["folder"], script["relative"]) == ("k8s", "scripts/push-images.sh")
    assert script["environment"] == ["HARBOR"] and script["used_by"][0]["slug"] == "01-deploy"

    # Values per portal; passwords and worked-out values are never kept.
    saved = await client.put(
        "/api/runbooks/variables", json={"values": {"HARBOR": " harbor.prod.local "}}, headers=admin
    )
    assert saved.status_code == 200, saved.text
    values = {v["name"]: v for v in saved.json()}
    assert values["HARBOR"]["value"] == "harbor.prod.local" and values["HARBOR"]["updated_by"] == "admin1"
    assert values["HARBOR"]["example"] == "registry.example" and values["HARBOR_PW"]["secret"]
    for refused in ({"HARBOR_PW": "x"}, {"ES_IP": "1.2.3.4"}, {"NOPE": "x"}, {"HARBOR": "a\nb"}):
        assert (
            await client.put("/api/runbooks/variables", json={"values": refused}, headers=admin)
        ).status_code == 400
    cleared = await client.put("/api/runbooks/variables", json={"values": {"HARBOR": ""}}, headers=admin)
    assert {v["name"]: v["value"] for v in cleared.json()}["HARBOR"] is None

    # The next import: one changed, one gone (kept as removed), one unchanged.
    newer = dict(REPO)
    newer["k8s/01-deploy.md"] = DEPLOY.replace(
        "Deploy Elasticsearch on ECK", "Deploy Elasticsearch 9.5 on ECK"
    )
    del newer["rhel-vms/03-upgrade.md"]
    preview = await client.post("/api/runbooks/import", json=upload(newer, True), headers=admin)
    changes = {c["path"]: c["change"] for c in preview.json()["runbooks"]}
    assert changes == {
        "k8s/01-deploy.md": "changed",
        "k8s/03-upgrade.md": "unchanged",
        "rhel-vms/03-upgrade.md": "removed",
    }
    await client.post("/api/runbooks/import", json=upload(newer, False), headers=admin)
    assert (await client.get("/api/runbooks/rhel-vms-03-upgrade", headers=admin)).status_code == 404
    versions = (await client.get("/api/runbooks/01-deploy/versions", headers=admin)).json()
    assert [v["version"] for v in versions] == [2, 1]
    first = (await client.get("/api/runbooks/01-deploy/versions/1", headers=admin)).json()
    assert first["title"] == "Deploy Elasticsearch on ECK"

    # Back in the repository: back in the portal, under its old short name.
    await client.post("/api/runbooks/import", json=upload(REPO, False), headers=admin)
    assert (await client.get("/api/runbooks/rhel-vms-03-upgrade", headers=admin)).status_code == 200

    bad = await client.post(
        "/api/runbooks/import", json=upload({"README.md": "# no header"}, True), headers=admin
    )
    assert bad.status_code == 400 and "topic" in bad.json()["detail"]

    async with app.state.sessionmaker() as db:
        actions = [a.action for a in await db.scalars(select(PortalAudit).order_by(PortalAudit.id))]
        assert actions.count("runbook.import") == 3 and "runbook.values" in actions
        assert len(list(await db.scalars(select(Runbook)))) == 3  # nothing deleted
