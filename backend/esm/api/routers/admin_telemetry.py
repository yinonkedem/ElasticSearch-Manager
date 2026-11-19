"""Admin: the telemetry store (an Elasticsearch cluster that keeps the history behind the charts)."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import Field

from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.api.routers.admin_inventory import ConnectionFields, _box
from esm.clusters import check_connection, connection, credentials_payload
from esm.es.client import ESError, ESUnavailable
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.config import SETTING, STATUS, load_setting, save_setting, store_config
from esm.telemetry.store import TelemetryStore

router = APIRouter(prefix="/api/admin/telemetry", tags=["admin"])


class TelemetryIn(ConnectionFields):
    prefix: str = Field(default="esm", pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    replicas: int = Field(default=1, ge=0, le=5)
    retention_days: int = Field(default=400, ge=7, le=3650)
    downsample_after_days: int = Field(default=30, ge=1, le=365)


@router.get("")
async def get_telemetry(db: DbSession, _: AdminUser, settings: AppSettings) -> dict[str, Any]:
    raw = await load_setting(db, SETTING)
    state = await load_setting(db, STATUS)
    if not raw:
        return {"configured": False, "status": state}
    username = None
    if raw.get("credentials_enc"):
        username = _box(settings).decrypt(raw["credentials_enc"]).get("username")
    public = {k: v for k, v in raw.items() if k not in ("credentials_enc", "ca_pem")}
    return {
        "configured": True,
        "config": {**public, "username": username, "has_ca": bool(raw.get("ca_pem"))},
        "status": state,
    }


@router.put("")
async def save_telemetry(
    body: TelemetryIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> dict[str, Any]:
    """Test the connection, create the lifecycle policy and index templates, then save."""
    box = _box(settings)
    previous = await load_setting(db, SETTING) or {}
    creds = credentials_payload(body.auth_type, body.username, body.password, body.api_key)
    if not (body.password or body.api_key) and previous.get("credentials_enc"):
        stored = box.decrypt(previous["credentials_enc"])
        creds = credentials_payload(
            body.auth_type,
            body.username or stored.get("username"),
            stored.get("password"),
            stored.get("api_key"),
        )
    ca_pem = body.ca_pem if body.ca_pem is not None else previous.get("ca_pem")
    conn = connection(body.hosts, body.tls_mode, ca_pem, creds)
    check = await check_connection(conn, settings)
    if not check["ok"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, check.get("error") or t("Connection failed"))

    raw = {
        "enabled": True,
        "hosts": body.hosts,
        "auth_type": body.auth_type,
        "tls_mode": body.tls_mode,
        "ca_pem": ca_pem,
        "credentials_enc": box.encrypt(creds),
        "prefix": body.prefix,
        "replicas": body.replicas,
        "retention_days": body.retention_days,
        "downsample_after_days": body.downsample_after_days,
    }
    config = store_config(raw, box)
    assert config is not None
    store = TelemetryStore(config, ca_bundle=settings.ca_bundle)
    try:
        result = await store.bootstrap()
    except (ValueError, ESError, ESUnavailable) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, t("Could not prepare the telemetry store: {exc}", exc=exc)
        ) from exc
    finally:
        await store.aclose()
    await save_setting(db, SETTING, raw, by=admin.username)
    record(
        db,
        "telemetry.configure",
        user=admin,
        target_type="telemetry",
        target_id=None,
        details={"hosts": body.hosts, "prefix": body.prefix},
        ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "bootstrap": result, "warnings": check["warnings"]}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disable_telemetry(request: Request, db: DbSession, admin: AdminUser) -> None:
    raw = await load_setting(db, SETTING)
    if raw:
        await save_setting(db, SETTING, {**raw, "enabled": False}, by=admin.username)
        record(
            db,
            "telemetry.disable",
            user=admin,
            target_type="telemetry",
            target_id=None,
            ip=client_ip(request),
        )
        await db.commit()
