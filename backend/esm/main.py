import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.responses import Response

from esm import __version__, i18n
from esm.api.routers import (
    admin_audit,
    admin_directory,
    admin_inventory,
    admin_notifications,
    admin_telemetry,
    advisor,
    audit,
    auth,
    automations,
    catalog,
    cluster_report,
    environments,
    fleet,
    guides,
    health,
    project_report,
    projects,
    reports,
    requests,
    runbooks,
    system,
    troubleshooting,
    users,
)
from esm.config import Settings, get_settings
from esm.db.migrate import head_revision
from esm.db.session import create_engine, create_sessionmaker
from esm.logs import configure_logging
from esm.telemetry.reader import TelemetryReader
from esm.web import mount_ui

# Everything is served from this origin: no CDNs, no external fonts (the portal runs air-gapped).
# 'unsafe-inline' styles are required by Ant Design's CSS-in-JS.
# The portal uses no camera, microphone, location or payments: no page (or injected script) may ask for them.
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=()"
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.database_url)
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.telemetry = TelemetryReader(settings)
        app.state.background = set()  # long tasks started by requests (disk usage analysis)
        try:
            yield
        finally:
            for task in app.state.background:
                task.cancel()
            await asyncio.gather(*app.state.background, return_exceptions=True)
            await app.state.telemetry.aclose()
            await engine.dispose()

    app = FastAPI(
        title="ES Manager",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.api_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.schema_head = head_revision()

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's answer, with the portal's own sentences as written (pydantic adds "Value error, ").
        errors = [
            {**error, "msg": str(error["ctx"]["error"])}
            if error.get("type") == "value_error" and "error" in error.get("ctx", {})
            else error
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Sentences the server writes follow the reader's language: the UI sends its own as Accept-Language.
        lang = i18n.negotiate(request.query_params.get("lang"), request.headers.get("accept-language"))
        token = i18n.set_language(lang)
        try:
            response = await call_next(request)
        finally:
            i18n.reset_language(token)
        response.headers.setdefault("Content-Language", lang)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        if settings.secure_cookies:  # served over HTTPS (behind the ingress): browsers keep to HTTPS
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    for router in (
        health.router,
        auth.router,
        users.router,
        environments.router,
        system.router,
        system.public_router,
        admin_inventory.router,
        admin_directory.router,
        admin_directory.public_router,
        admin_telemetry.router,
        admin_audit.router,
        admin_notifications.router,
        fleet.router,
        catalog.router,
        projects.router,
        requests.router,
        audit.router,
        advisor.router,
        reports.router,
        guides.router,
        automations.router,
        project_report.router,
        cluster_report.router,
        runbooks.router,
        troubleshooting.router,
    ):
        app.include_router(router)
    mount_ui(app, settings.static_dir)
    return app
