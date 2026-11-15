"""Serves the built React UI from the same process as the API (one image, no separate web server)."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Paths the UI must never shadow, even for unknown sub-paths (they return JSON 404s instead).
RESERVED_PREFIXES = frozenset({"api", "ingest", "healthz", "readyz"})

NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>ES Manager</title>
<body style="font-family: system-ui, sans-serif; padding: 48px; color: #0b0b0b">
<h1>The web interface is not built yet</h1>
<p>Build it with <code>cd frontend &amp;&amp; npm run build</code>, then reload this page.</p>
<p>The API itself is running: <a href="/readyz">/readyz</a>.</p>
</body>"""


class ImmutableStaticFiles(StaticFiles):
    """Vite puts a content hash in every asset file name, so browsers may cache them forever."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def mount_ui(app: FastAPI, static_dir: Path | None) -> None:
    if static_dir is None:
        return
    root = static_dir.resolve()
    # check_dir=False: the UI may be built (or rebuilt) after the API has started.
    app.mount("/assets", ImmutableStaticFiles(directory=root / "assets", check_dir=False), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path.split("/", 1)[0] in RESERVED_PREFIXES:
            raise HTTPException(404)
        index = root / "index.html"
        if not index.is_file():
            return HTMLResponse(NOT_BUILT, status_code=503)
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)
        # Read from disk on every request (never cached in memory): after a rebuild of the UI, index.html must
        # point at the new asset files. Client-side routes (/fleet, /catalog/...) all load this page.
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})
