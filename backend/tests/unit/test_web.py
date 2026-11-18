"""The single-page UI is served next to the API without shadowing API routes."""

from pathlib import Path

import httpx
import pytest

from esm.config import Settings
from esm.main import create_app


@pytest.fixture
def ui_dir(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>ES Manager</title>")
    (tmp_path / "assets" / "app-1234.js").write_text("console.log('ui')")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    return tmp_path


@pytest.fixture
async def client(ui_dir: Path) -> httpx.AsyncClient:
    # No database needed: these routes never touch it, and the engine connects lazily.
    app = create_app(Settings(static_dir=ui_dir, log_json=False, log_level="WARNING"))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


async def test_client_side_routes_load_the_app(client: httpx.AsyncClient) -> None:
    for path in ("/", "/fleet", "/catalog/prod-a/logs-app"):
        response = await client.get(path)
        assert response.status_code == 200
        assert "ES Manager" in response.text
        assert response.headers["cache-control"] == "no-cache"


async def test_hashed_assets_are_cached_forever(client: httpx.AsyncClient) -> None:
    response = await client.get("/assets/app-1234.js")
    assert response.status_code == 200
    assert "immutable" in response.headers["cache-control"]


async def test_root_files_are_served(client: httpx.AsyncClient) -> None:
    response = await client.get("/favicon.svg")
    assert response.status_code == 200
    assert response.text == "<svg/>"


async def test_unknown_api_paths_are_json_404s(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


async def test_path_traversal_falls_back_to_the_app(client: httpx.AsyncClient) -> None:
    response = await client.get("/..%2f..%2fetc/passwd")
    assert response.status_code == 200
    assert "ES Manager" in response.text


async def test_security_headers(client: httpx.AsyncClient, ui_dir: Path) -> None:
    response = await client.get("/")
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cross-origin-opener-policy"] == "same-origin"
    assert "camera=()" in response.headers["permissions-policy"]
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    for secure, hsts in ((True, "max-age=31536000"), (False, None)):
        # Secure cookies: served over HTTPS, so browsers keep to it. Plain HTTP on purpose: no HSTS, which
        # would lock browsers out.
        settings = Settings(
            _env_file=None, static_dir=ui_dir, log_json=False, log_level="WARNING", secure_cookies=secure
        )
        transport = httpx.ASGITransport(app=create_app(settings))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            assert (await http.get("/")).headers.get("strict-transport-security") == hsts


async def test_a_rebuilt_ui_is_served_without_restarting(ui_dir: Path) -> None:
    """Regression: index.html used to be cached at startup, so a rebuild pointed browsers at deleted files."""
    app = create_app(Settings(static_dir=ui_dir, log_json=False, log_level="WARNING"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        assert "app-1234.js" not in (await client.get("/")).text
        (ui_dir / "index.html").write_text('<!doctype html><script src="/assets/app-5678.js"></script>')
        (ui_dir / "assets" / "app-5678.js").write_text("console.log('new build')")
        page = await client.get("/catalog")
        assert "app-5678.js" in page.text
        assert (await client.get("/assets/app-5678.js")).status_code == 200


async def test_missing_ui_explains_itself(tmp_path: Path) -> None:
    app = create_app(Settings(static_dir=tmp_path / "not-built", log_json=False, log_level="WARNING"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get("/")
        assert response.status_code == 503
        assert "not built yet" in response.text
        assert (await client.get("/healthz")).status_code == 200
