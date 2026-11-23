"""The portals of the other environments: addresses the DBA team lists, shown to everyone who signs in."""

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import PortalAudit
from tests.conftest import Login, MakeUser

LINKS = "/api/system/portal-links"
PROD = {"name": "Production", "url": "https://esm.prod.example.local/", "color": "#B42318"}
TEST = {"name": "  Test   portal ", "url": "http://esm.test.example.local:8443/esm", "color": ""}


async def test_the_dba_team_lists_the_other_portals_and_everyone_sees_them(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("dba")
    await make_user("dana", roles=("developer",))
    assert (await client.get(LINKS)).status_code == 401  # people who signed in only
    admin = {"X-CSRF-Token": await login("dba")}
    assert (await client.get(LINKS)).json() == []

    saved = await client.put(LINKS, json={"links": [PROD, TEST]}, headers=admin)
    assert saved.status_code == 200, saved.text
    expected = [
        {"name": "Production", "url": "https://esm.prod.example.local", "color": "#b42318"},
        {"name": "Test portal", "url": "http://esm.test.example.local:8443/esm", "color": None},
    ]
    assert saved.json() == expected

    developer = {"X-CSRF-Token": await login("dana")}
    assert (await client.get(LINKS)).json() == expected
    assert (await client.put(LINKS, json={"links": []}, headers=developer)).status_code == 403

    async with app.state.sessionmaker() as db:
        audited = (await db.scalars(select(PortalAudit).where(PortalAudit.action == "portal.links"))).all()
        assert [(a.username, a.details["links"]) for a in audited] == [("dba", expected)]


async def test_only_web_addresses_of_portals_are_kept(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("dba")
    admin = {"X-CSRF-Token": await login("dba")}
    for bad in (
        {"name": "x", "url": "javascript:alert(1)"},
        {"name": "x", "url": "ftp://esm.example.local"},
        {"name": "x", "url": "esm.example.local"},
        {"name": "x", "url": "https://"},
        {"name": "x", "url": "https://esm.example.local:99999"},
        {"name": "x", "url": "https://user:secret@esm.example.local"},
        {"name": "x", "url": "https://esm.example.local/?next=/admin"},
        {"name": "x", "url": "https://esm.example.local/#top"},
        {"name": "x", "url": "https://esm.example .local"},
        {"name": "   ", "url": "https://esm.example.local"},
        {"name": "x", "url": "https://esm.example.local", "color": "red"},
    ):
        response = await client.put(LINKS, json={"links": [bad]}, headers=admin)
        assert response.status_code == 422, bad

    twice = await client.put(
        LINKS, json={"links": [PROD, {**PROD, "url": "https://ESM.prod.example.local"}]}, headers=admin
    )
    assert twice.status_code == 422
    # The portal's own sentence, as written: no "Value error, " before it.
    assert twice.json()["detail"][0]["msg"] == "https://ESM.prod.example.local is listed twice"
    many = [{"name": f"Portal {n}", "url": f"https://esm-{n}.example.local"} for n in range(13)]
    assert (await client.put(LINKS, json={"links": many}, headers=admin)).status_code == 422

    hebrew = await client.put(
        LINKS, json={"links": [{"name": "x", "url": "ftp://x"}]}, headers={**admin, "Accept-Language": "he"}
    )
    assert "כתובת של פורטל מתחילה" in hebrew.json()["detail"][0]["msg"]
    assert (await client.get(LINKS)).json() == []  # nothing was saved
