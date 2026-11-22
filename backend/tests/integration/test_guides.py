"""Guides and runbooks: everyone reads guides, only admins read runbooks and write; every save is a version;
pictures are served by the portal; files and another portal's export are imported."""

import base64
import io
import zipfile

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import PortalAudit
from tests.conftest import Login, MakeUser

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def test_guides_for_everyone_and_runbooks_for_the_team(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("admin1")
    await make_user("dana", roles=("developer",))
    admin = {"X-CSRF-Token": await login("admin1")}

    # A picture is uploaded while the guide is new, and belongs to it once the guide is saved.
    picture = await client.post(
        "/api/guides/new/images", json={"filename": "fw.png", "data": b64(PNG)}, headers=admin
    )
    assert picture.status_code == 200, picture.text
    image = picture.json()
    assert image["markdown"] == f"![fw]({image['url']})"
    guide = {
        "title": "Send logs with Logstash",
        "summary": "Firewall, then the pipeline in Kibana",
        "body": f"1. Ask for a FW rule\n\n{image['markdown']}",
        "audience": "everyone",
        "category": "Ingest",
        "tags": ["Logstash", "logstash", " "],
    }
    created = await client.post("/api/guides", json=guide, headers=admin)
    assert created.status_code == 201, created.text
    assert created.json()["slug"] == "send-logs-with-logstash" and created.json()["tags"] == ["logstash"]
    runbook = {
        "title": "Deploy a new cluster",
        "body": "Secret steps",
        "audience": "team",
        "category": "Runbooks",
    }
    assert (await client.post("/api/guides", json=runbook, headers=admin)).status_code == 201
    hebrew = await client.post(
        "/api/guides", json={"title": "התקנת Metricbeat", "body": "שלבים"}, headers=admin
    )
    assert hebrew.json()["slug"] == "metricbeat"

    # A developer reads the guide and its picture, never the runbook, and cannot write.
    dev = {"X-CSRF-Token": await login("dana")}
    listed = [g["slug"] for g in (await client.get("/api/guides")).json()]
    assert "send-logs-with-logstash" in listed and "deploy-a-new-cluster" not in listed
    assert (await client.get("/api/guides?tag=logstash")).json()[0]["slug"] == "send-logs-with-logstash"
    assert (await client.get("/api/guides?q=firewall")).json()[0]["slug"] == "send-logs-with-logstash"
    assert (await client.get("/api/guides/deploy-a-new-cluster")).status_code == 404
    assert "Runbooks" not in (await client.get("/api/guides/categories")).json()
    served = await client.get(image["url"])
    assert served.status_code == 200 and served.headers["content-type"] == "image/png"
    assert (await client.post("/api/guides", json=guide, headers=dev)).status_code == 403

    # Edits are versions; an edit that started from an older version is refused; any version comes back.
    admin = {"X-CSRF-Token": await login("admin1")}
    first = (await client.get("/api/guides/send-logs-with-logstash")).json()
    edit = {**guide, "body": "1. Ask for a FW rule to port 5044", "version": first["version"]}
    saved = await client.put("/api/guides/send-logs-with-logstash", json=edit, headers=admin)
    assert saved.json()["version"] == 2
    stale = await client.put("/api/guides/send-logs-with-logstash", json=edit, headers=admin)
    assert stale.status_code == 409 and "admin1" in stale.json()["detail"]
    versions = (await client.get("/api/guides/send-logs-with-logstash/versions")).json()
    assert [v["version"] for v in versions] == [2, 1]
    restored = await client.post("/api/guides/send-logs-with-logstash/versions/1/restore", headers=admin)
    assert restored.json()["version"] == 3 and image["url"] in restored.json()["body"]

    # Not pictures: refused.
    refused = await client.post(
        "/api/guides/send-logs-with-logstash/images",
        json={"filename": "x.svg", "data": b64(b"<svg/>")},
        headers=admin,
    )
    assert refused.status_code == 400

    deleted = await client.delete("/api/guides/send-logs-with-logstash", headers=admin)
    assert deleted.status_code == 204
    assert (await client.get(image["url"])).status_code == 404
    async with app.state.sessionmaker() as db:
        actions = set(await db.scalars(select(PortalAudit.action).where(PortalAudit.action.like("guide.%"))))
    assert {"guide.create", "guide.update", "guide.restore", "guide.delete"} <= actions


async def test_files_and_exports_are_imported(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("admin1")
    admin = {"X-CSRF-Token": await login("admin1")}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("Beats/install-filebeat.md", "# Install Filebeat\n\n![config](shots/config.png)\n")
        z.writestr("Beats/shots/config.png", PNG)
    files = [
        {"name": "docs.zip", "data": b64(buffer.getvalue())},
        {"name": "connect-s3.md", "data": b64(b"# Connect S3\n\nKeys go in the keystore.")},
        {"name": "fw.txt", "data": b64("פתיחת FW".encode("cp1255"))},
    ]
    imported = await client.post("/api/guides/import", json={"files": files}, headers=admin)
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert {g["slug"] for g in result["guides"]} == {"install-filebeat", "connect-s3", "fw"}
    filebeat = (await client.get("/api/guides/install-filebeat")).json()
    assert filebeat["category"] == "Beats" and filebeat["audience"] == "team"  # runbooks unless chosen
    assert "![config](/api/guides/images/" in filebeat["body"]
    assert (await client.get("/api/guides/fw")).json()["body"] == "פתיחת FW"

    # The export goes to another environment's portal; importing it again here updates the same guides.
    exported = await client.get("/api/guides/export")
    assert exported.status_code == 200 and exported.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
        assert "manifest.json" in z.namelist() and "guides/install-filebeat.md" in z.namelist()
    again = await client.post(
        "/api/guides/import",
        json={"files": [{"name": "export.zip", "data": b64(exported.content)}], "replace": True},
        headers=admin,
    )
    assert all(g["updated"] for g in again.json()["guides"])
    filebeat = (await client.get("/api/guides/install-filebeat")).json()
    assert filebeat["version"] == 2 and filebeat["category"] == "Beats"
    shown = await client.get(filebeat["body"].split("](", 1)[1].split(")", 1)[0])
    assert shown.status_code == 200 and shown.content == PNG

    broken = await client.post(
        "/api/guides/import", json={"files": [{"name": "x.zip", "data": b64(b"nope")}]}, headers=admin
    )
    assert broken.status_code == 400 and "x.zip" in broken.json()["detail"]


async def test_a_word_document_becomes_a_guide_and_stays_downloadable(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    from tests.unit.test_docx import docx

    await make_user("admin1")
    admin = {"X-CSRF-Token": await login("admin1")}
    word = docx()
    files = [{"name": "Logstash guide.docx", "data": b64(word)}]
    imported = await client.post(
        "/api/guides/import", json={"files": files, "audience": "everyone"}, headers=admin
    )
    assert imported.status_code == 200, imported.text
    assert [(g["slug"], g["title"]) for g in imported.json()["guides"]] == [
        ("logstash-guide", "Send logs with Logstash")
    ]
    guide = (await client.get("/api/guides/logstash-guide")).json()
    assert (
        "Ask for a **firewall** rule" in guide["body"] and "![the rule](/api/guides/images/" in guide["body"]
    )
    assert [(f["filename"], f["size"]) for f in guide["files"]] == [("Logstash guide.docx", len(word))]
    original = await client.get(f"/api/guides/logstash-guide/files/{guide['files'][0]['id']}")
    assert original.status_code == 200 and original.content == word
    assert "filename*=UTF-8''Logstash%20guide.docx" in original.headers["content-disposition"]

    # The export carries the Word file; importing it again keeps one original, not two.
    exported = (await client.get("/api/guides/export")).content
    with zipfile.ZipFile(io.BytesIO(exported)) as z:
        assert "files/logstash-guide/Logstash guide.docx" in z.namelist()
    again = await client.post(
        "/api/guides/import",
        json={"files": [{"name": "export.zip", "data": b64(exported)}], "replace": True},
        headers=admin,
    )
    assert [g["slug"] for g in again.json()["guides"]] == ["logstash-guide"]
    assert len((await client.get("/api/guides/logstash-guide")).json()["files"]) == 1

    broken = await client.post(
        "/api/guides/import", json={"files": [{"name": "old.docx", "data": b64(b"PK no")}]}, headers=admin
    )
    assert broken.status_code == 400 and "old.docx" in broken.json()["detail"]
