import httpx

from tests.conftest import Login, MakeUser

NEW_USER = {"username": "dana", "password": "a-strong-password-1", "roles": ["developer"]}


async def test_environments_are_seeded_in_order(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("viewer1", roles=("viewer",))
    await login("viewer1")
    response = await client.get("/api/environments")
    assert response.status_code == 200
    assert [e["slug"] for e in response.json()] == ["prod", "test", "dev"]
    assert response.json()[0]["is_production"] is True


async def test_viewer_cannot_manage_users(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("viewer1", roles=("viewer",))
    csrf = await login("viewer1")
    assert (await client.get("/api/admin/users")).status_code == 403
    response = await client.post("/api/admin/users", json=NEW_USER, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 403


async def test_admin_creates_user_who_can_sign_in(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("admin1")
    csrf = await login("admin1")
    created = await client.post("/api/admin/users", json=NEW_USER, headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201, created.text
    assert created.json()["roles"] == ["developer"]

    duplicate = await client.post("/api/admin/users", json=NEW_USER, headers={"X-CSRF-Token": csrf})
    assert duplicate.status_code == 409

    weak = await client.post(
        "/api/admin/users",
        json={**NEW_USER, "username": "eve", "password": "short"},
        headers={"X-CSRF-Token": csrf},
    )
    assert weak.status_code == 422

    await login("dana", "a-strong-password-1")
    assert (await client.get("/api/auth/me")).json()["user"]["roles"] == ["developer"]


async def test_admin_cannot_lock_themselves_out(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    admin_id = await make_user("admin1")
    csrf = await login("admin1")
    for body in ({"disabled": True}, {"roles": ["viewer"]}):
        response = await client.patch(
            f"/api/admin/users/{admin_id}", json=body, headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 400


async def test_disabling_a_user_ends_their_sessions(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    victim_id = await make_user("frank", roles=("viewer",))
    await make_user("admin1")

    # Frank signs in first; then the admin (same client, so the cookie is replaced) disables him.
    await login("frank")
    frank_cookie = client.cookies.get("esm_session")
    csrf = await login("admin1")
    response = await client.patch(
        f"/api/admin/users/{victim_id}", json={"disabled": True}, headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200
    assert response.json()["disabled"] is True

    client.cookies.set("esm_session", frank_cookie or "")
    assert (await client.get("/api/auth/me")).status_code == 401
