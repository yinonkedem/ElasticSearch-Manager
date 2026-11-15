"""Serves the built React UI from the same process as the API (one image, no separate web server)."""

from pathlib import Path

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Paths the UI must never shadow, even for unknown sub-paths (they return JSON 404s instead).
RESERVED_PREFIXES = frozenset({"api", "ingest", "healthz", "readyz"})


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
    index = root / "index.html"
    if not index.is_file():
        # In development the UI may simply not be built yet (`cd frontend && npm run build`).
        structlog.get_logger("esm.web").warning("ui.not_found", static_dir=str(root))
        return
    if (root / "assets").is_dir():
        app.mount("/assets", ImmutableStaticFiles(directory=root / "assets"), name="assets")
    index_html = index.read_text("utf-8")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path.split("/", 1)[0] in RESERVED_PREFIXES:
            raise HTTPException(404)
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)
        # Client-side routes (/fleet, /catalog/...) all load the single-page app.
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})
