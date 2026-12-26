"""Runbooks: admins only; a .zip is checked before it is applied; a new import makes versions and keeps what
left the repository as removed; the variables' values are kept per portal, never passwords."""

import base64

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm import runbook_import, runbook_library
from esm.db.models import PortalAudit, Runbook
from tests.conftest import Login, MakeUser
from tests.unit.test_runbooks import DEPLOY, DEPLOY_HE, ENV, PUSH, UPGRADE, make_zip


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


async def test_runbooks_that_come_with_es_manager(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    library = runbook_library.library()
    total = len(library.runbooks) + len(library.files)
    await make_user("admin1")
    await make_user("vera", roles=("viewer",))
    viewer = {"X-CSRF-Token": await login("vera")}
    assert (await client.get("/api/runbooks/builtin", headers=viewer)).status_code == 403
    admin = {"X-CSRF-Token": await login("admin1")}

    info = (await client.get("/api/runbooks/builtin", headers=admin)).json()
    assert info["available"] and info["runbooks"] == len(library.runbooks) and info["newer"] == total
    assert info["commit"] == runbook_library.source().commit  # type: ignore[union-attr]

    preview = await client.post("/api/runbooks/import/builtin", json={"dry_run": True}, headers=admin)
    assert preview.status_code == 200 and preview.json()["applied"] is False
    assert {c["change"] for c in preview.json()["runbooks"]} == {"new"}
    assert (await client.get("/api/runbooks", headers=admin)).json()["runbooks"] == []

    applied = await client.post("/api/runbooks/import/builtin", json={"dry_run": False}, headers=admin)
    assert applied.json()["applied"] is True
    slugs = {
        r["path"]: r["slug"] for r in (await client.get("/api/runbooks", headers=admin)).json()["runbooks"]
    }
    assert slugs["rhel-vms/upgrade-9.3.3-to-9.5.7/01-upgrade-with-scripts.md"] == "01-upgrade-with-scripts"
    assert slugs["rhel-vms/elk-airgap/01-deploy.md"] in {"01-deploy", "elk-airgap-01-deploy"}
    manual = (await client.get("/api/runbooks/02-upgrade-manual", headers=admin)).json()
    assert manual["topic"] == "Upgrade" and manual["platform"] == "vms"
    assert (await client.get("/api/runbooks/builtin", headers=admin)).json()["newer"] == 0

    # A newer .zip from git after the copy: the copy's older version is not offered as newer
    newer = {path: data for path, data in runbook_library.entries().items()}
    upgrade = "rhel-vms/upgrade-9.3.3-to-9.5.7/02-upgrade-manual.md"
    newer[upgrade] = newer[upgrade] + b"\nOne more line.\n"
    zipped = await client.post("/api/runbooks/import", json=upload(newer, False), headers=admin)
    assert zipped.status_code == 200, zipped.text
    assert (await client.get("/api/runbooks/builtin", headers=admin)).json()["newer"] == 0
    again = await client.post("/api/runbooks/import/builtin", json={"dry_run": True}, headers=admin)
    assert {c["path"]: c["change"] for c in again.json()["runbooks"]}[upgrade] == "changed"

    async with app.state.sessionmaker() as db:
        audit = [a for a in await db.scalars(select(PortalAudit).order_by(PortalAudit.id))]
        imports = [a.details for a in audit if a.action == "runbook.import"]
        assert imports[0]["source"] == "built-in" and imports[0]["new"] == total
        assert imports[1]["source"] == "zip"


async def test_a_new_portal_starts_with_them(app: FastAPI) -> None:
    async with app.state.sessionmaker() as db:
        first = await runbook_import.seed_builtin(db)
    assert first is not None and first.applied
    async with app.state.sessionmaker() as db:
        assert await runbook_import.seed_builtin(db) is None  # a portal with runbooks is never seeded again
        books = list(await db.scalars(select(Runbook)))
        assert len(books) == len(runbook_library.library().runbooks)
        assert {b.imported_by for b in books} == {"ES Manager"}
        audit = list(await db.scalars(select(PortalAudit).where(PortalAudit.action == "runbook.import")))
        assert len(audit) == 1 and audit[0].username == "ES Manager" and audit[0].user_id is None


async def test_a_runbook_in_two_languages(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("admin1")
    admin = {"X-CSRF-Token": await login("admin1")}
    await client.post("/api/runbooks/import", json=upload(REPO, False), headers=admin)

    # The Hebrew comes later, next to the English: the runbook changes, it does not become a second one.
    both = {**REPO, "k8s/01-deploy.he.md": DEPLOY_HE}
    preview = (await client.post("/api/runbooks/import", json=upload(both, True), headers=admin)).json()
    deploy_change = next(c for c in preview["runbooks"] if c["path"] == "k8s/01-deploy.md")
    assert (deploy_change["change"], deploy_change["languages"]) == ("changed", ["he"])
    assert len(preview["runbooks"]) == 3
    await client.post("/api/runbooks/import", json=upload(both, False), headers=admin)

    listed = next(
        r for r in (await client.get("/api/runbooks")).json()["runbooks"] if r["slug"] == "01-deploy"
    )
    assert listed["languages"] == {"he": {"title": "פריסת Elasticsearch על ECK", "topic": "פריסת cluster"}}
    deploy = (await client.get("/api/runbooks/01-deploy")).json()
    assert deploy["bodies"]["he"].lstrip().startswith("ראו") and "Deploy" not in deploy["bodies"]["he"]
    assert deploy["links"]["scripts/push-images.sh"].startswith("/runbooks/files/")  # from either language
    versions = (await client.get("/api/runbooks/01-deploy/versions")).json()
    assert [v["version"] for v in versions] == [2, 1]
