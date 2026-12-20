"""The advisor end to end on prod-a's captured state: findings open, resolve and reopen; admins acknowledge,
suppress and tune rules; viewers read; the team is told by webhook and email; and the reports."""

import json
import smtplib
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, ClassVar

import httpx
import pytest
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.advisor.engine import run_advisor
from esm.advisor.notify import notify
from esm.config import Settings
from esm.db.models import AdvisorFinding, EsObject, Project, ProjectMember
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline


async def _findings(app: FastAPI) -> dict[tuple[str, str], AdvisorFinding]:
    async with app.state.sessionmaker() as db:
        return {(f.rule, f.object_key): f for f in await db.scalars(select(AdvisorFinding))}


async def _set_roles(app: FastAPI, cluster_id: int, user: str, roles: list[str]) -> None:
    async with app.state.sessionmaker() as db:
        row = await db.scalar(
            select(EsObject).where(
                EsObject.cluster_id == cluster_id, EsObject.kind == "user", EsObject.name == user
            )
        )
        assert row
        row.body = {**row.body, "roles": roles}
        await db.commit()


async def test_findings_open_resolve_reopen_and_are_handled_by_admins(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    result = await run_advisor(app.state.sessionmaker)
    assert not result.errors
    found = await _findings(app)
    for expected in [
        ("mapping.type_conflict", "tpl:app-legacy:app-legacy-*"),
        ("security.superuser", "dev-bob"),
        ("resilience.single_node", "prod-a"),
        ("modes.logs_in_indices", "tpl:app-legacy:app-legacy-*"),
    ]:
        assert expected in found, f"{expected} not in {sorted(found)}"
    assert any(rule == "security.key_no_expiry" for rule, _ in found)
    assert all(f.status == "open" for f in found.values())

    # dev-bob loses superuser: the finding resolves. He gets it back: it reopens.
    await _set_roles(app, cluster_id, "dev-bob", ["payments_reader"])
    assert (await run_advisor(app.state.sessionmaker)).resolved >= 1
    assert (await _findings(app))[("security.superuser", "dev-bob")].status == "resolved"
    await _set_roles(app, cluster_id, "dev-bob", ["superuser"])
    reopened = await run_advisor(app.state.sessionmaker)
    bob = (await _findings(app))[("security.superuser", "dev-bob")]
    assert bob.status == "open" and bob.reopened == 1 and bob.id in reopened.opened

    # An admin acknowledges it: it stays acknowledged while it is seen.
    answer = await client.post(
        f"/api/advisor/findings/{bob.id}/status",
        json={"action": "acknowledge", "note": "asked Bob"},
        headers=headers,
    )
    assert answer.status_code == 200 and answer.json()["status"] == "acknowledged"
    await run_advisor(app.state.sessionmaker)
    assert (await _findings(app))[("security.superuser", "dev-bob")].status == "acknowledged"

    # Suppressed until a time already past: the next check opens it again.
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    await client.post(
        f"/api/advisor/findings/{bob.id}/status", json={"action": "suppress", "until": past}, headers=headers
    )
    await run_advisor(app.state.sessionmaker)
    assert (await _findings(app))[("security.superuser", "dev-bob")].status == "open"

    listed = (await client.get("/api/advisor/findings", params={"category": "security"})).json()
    assert any(f["title"] == "User dev-bob is a superuser" and f["cluster"] == "Prod A" for f in listed)
    summary = (await client.get("/api/advisor/summary")).json()
    assert summary["open"]["warning"] >= 3 and summary["last_run"]["findings"] >= 4

    # Rules: turning one off resolves its findings at once; values must have the right kind.
    rules = {r["key"]: r for r in (await client.get("/api/advisor/rules")).json()}
    assert (
        rules["security.superuser"]["values"] == {"allowed": ["elastic"]}
        and rules["security.superuser"]["active"] >= 1
    )
    off = await client.put("/api/advisor/rules/security.superuser", json={"enabled": False}, headers=headers)
    assert off.status_code == 200 and off.json()["active"] == 0
    bad = await client.put(
        "/api/advisor/rules/mapping.field_limit", json={"values": {"warn_ratio": "high"}}, headers=headers
    )
    assert bad.status_code == 400


async def test_viewers_read_findings_and_developers_see_their_projects(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    _cluster_id, _headers = await baseline(app, client, make_user, login)
    async with app.state.sessionmaker() as db:
        legacy = Project(slug="legacy-jobs", name="Legacy jobs")
        other = Project(slug="other", name="Other")
        db.add_all([legacy, other])
        await db.commit()
        legacy_id, other_id = legacy.id, other.id
    await run_advisor(app.state.sessionmaker)
    async with app.state.sessionmaker() as db:  # app-legacy's findings belong to legacy-jobs
        for row in await db.scalars(
            select(AdvisorFinding).where(AdvisorFinding.family_key.like("tpl:app-legacy%"))
        ):
            row.project_id = legacy_id
        await db.commit()

    await make_user("viewer1", roles=("viewer",))
    viewer = {"X-CSRF-Token": await login("viewer1")}
    listed = (await client.get("/api/advisor/findings")).json()
    assert listed and (await client.get("/api/advisor/rules")).status_code == 200
    denied = await client.post(
        f"/api/advisor/findings/{listed[0]['id']}/status", json={"action": "acknowledge"}, headers=viewer
    )
    assert denied.status_code == 403

    developer_id = await make_user("dana", roles=("developer",))
    async with app.state.sessionmaker() as db:
        db.add(ProjectMember(project_id=legacy_id, user_id=developer_id))
        await db.commit()
    await login("dana")
    assert (await client.get("/api/advisor/findings")).status_code == 403
    mine = (await client.get(f"/api/advisor/projects/{legacy_id}")).json()
    assert mine and all(f["project"] == "legacy-jobs" for f in mine)
    assert (await client.get(f"/api/advisor/projects/{other_id}")).status_code == 404


class FakeSMTP:
    sent: ClassVar[list[EmailMessage]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host = host

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def starttls(self, context: Any = None) -> None:
        raise AssertionError("this server takes plain SMTP")

    def login(self, user: str, password: str) -> None:
        return None

    def send_message(self, message: EmailMessage) -> None:
        FakeSMTP.sent.append(message)


async def test_new_findings_are_sent_once_by_webhook_and_email(
    app: FastAPI,
    client: httpx.AsyncClient,
    make_user: MakeUser,
    login: Login,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _cluster_id, headers = await baseline(app, client, make_user, login)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent = []
    saved = await client.put(
        "/api/admin/notifications",
        json={
            "enabled": True,
            "min_severity": "warning",
            "portal_url": "https://esm.prod.example",
            "webhook": {"enabled": True, "url": "https://chat.example/hooks/abc123"},
            "email": {
                "enabled": True,
                "host": "smtp.example",
                "port": 25,
                "security": "none",
                "sender": "esm@example",
                "recipients": ["dba@example"],
            },
        },
        headers=headers,
    )
    assert saved.status_code == 200 and saved.json()["webhook"] == {"enabled": True, "has_url": True}
    assert "abc123" not in saved.text  # the address may hold a token: never shown again

    posted: list[dict[str, Any]] = []
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://chat.example/hooks/abc123").mock(
            side_effect=lambda r: posted.append(json.loads(r.content)) or httpx.Response(200)
        )
        mock.route(host="test").pass_through()
        # On demand the checks run on Check now, and it sends what is new (no 15-minute loop to do it).
        ran = await client.post("/api/advisor/run", headers=headers)
        assert ran.status_code == 200 and ran.json()["notified"] >= 3
        assert await notify(app.state.sessionmaker, settings) == 0  # nobody is told twice
        test = await client.post(
            "/api/admin/notifications/test", json={"channel": "webhook"}, headers=headers
        )
        assert test.json() == {"ok": True, "error": None}
    assert len(posted) == 2 and "new finding(s)" in posted[0]["text"]
    assert any(
        f["link"] and f["link"].startswith("https://esm.prod.example/advisor") for f in posted[0]["findings"]
    )
    assert len(FakeSMTP.sent) == 1 and FakeSMTP.sent[0]["To"] == "dba@example"
    assert "User dev-bob is a superuser" in FakeSMTP.sent[0].get_content()
    async with app.state.sessionmaker() as db:
        warnings = [f for f in await db.scalars(select(AdvisorFinding)) if f.severity != "info"]
        assert warnings and all(f.notified_at for f in warnings)


async def test_reports_without_a_telemetry_store(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await baseline(app, client, make_user, login)
    capacity = (await client.get("/api/reports/capacity")).json()
    assert capacity["configured"] is False
    [prod] = capacity["clusters"]
    assert prod["cluster"] == "Prod A" and prod["disk_total"] > 0 and prod["days_to_watermark"] is None
    showback = (await client.get("/api/reports/showback")).json()
    assert showback["audit"] is False and showback["projects"][0]["project"] == "(no project)"
    times = (await client.get("/api/reports/requests")).json()
    assert times["stages"]["to_decision"]["count"] == 0
    exported = await client.get("/api/reports/showback.csv")
    assert exported.headers["content-type"].startswith("text/csv")
    assert exported.text.splitlines()[0].startswith("project,name,patterns")
