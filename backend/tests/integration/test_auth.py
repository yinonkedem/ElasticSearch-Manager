import httpx

from tests.conftest import Login, MakeUser


async def test_readiness_reports_schema_at_head(client: httpx.AsyncClient) -> None:
    response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_login_me_logout(client: httpx.AsyncClient, make_user: MakeUser, login: Login) -> None:
    await make_user("alice")
    csrf = await login("Alice")  # usernames are case-insensitive

    me = await client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "alice"
    assert me.json()["csrf_token"] == csrf

    # Unsafe methods require the CSRF header.
    assert (await client.post("/api/auth/logout")).status_code == 403
    assert (await client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_session_cookie_is_http_only(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    await make_user("alice")
    response = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "correct-horse-battery"}
    )
    cookie = response.headers["set-cookie"].lower()
    assert "esm_session=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


async def test_wrong_password_then_lockout(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    await make_user("bob")
    for _ in range(3):  # login_max_failures=3 in the test settings
        response = await client.post("/api/auth/login", json={"username": "bob", "password": "nope"})
        assert response.status_code == 401
    # Locked out now, even with the right password.
    response = await client.post(
        "/api/auth/login", json={"username": "bob", "password": "correct-horse-battery"}
    )
    assert response.status_code == 429


async def test_unknown_user_and_disabled_user_get_the_same_answer(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    await make_user("carol", disabled=True)
    unknown = await client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    disabled = await client.post(
        "/api/auth/login", json={"username": "carol", "password": "correct-horse-battery"}
    )
    assert unknown.status_code == disabled.status_code == 401
    assert unknown.json() == disabled.json()


async def test_api_requires_sign_in(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/environments")).status_code == 401
    assert (await client.get("/api/admin/users")).status_code == 401
