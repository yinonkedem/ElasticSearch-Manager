"""Telemetry store settings (app setting "telemetry") and the writer the worker uses."""

import time
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.catalog.mappings import canonical_json
from esm.clusters import connection, secret_box
from esm.config import Settings
from esm.crypto import SecretBox
from esm.db.models import AppSetting
from esm.telemetry.store import TelemetryConfig, TelemetryStore

log = structlog.get_logger("esm.telemetry")

SETTING = "telemetry"
STATUS = "telemetry_status"


async def load_setting(db: AsyncSession, key: str) -> dict[str, Any] | None:
    row = await db.get(AppSetting, key)
    return row.value if row else None


async def save_setting(db: AsyncSession, key: str, value: dict[str, Any], by: str | None = None) -> None:
    await db.execute(
        insert(AppSetting)
        .values(key=key, value=value, updated_by=by)
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_by": by, "updated_at": datetime.now(UTC)}
        )
    )


def store_config(raw: dict[str, Any] | None, box: SecretBox) -> TelemetryConfig | None:
    if not raw or not raw.get("enabled", True) or not raw.get("hosts"):
        return None
    credentials = box.decrypt(raw["credentials_enc"]) if raw.get("credentials_enc") else {}
    return TelemetryConfig(
        conn=connection(raw["hosts"], raw.get("tls_mode", "strict"), raw.get("ca_pem"), credentials),
        prefix=raw.get("prefix", "esm"),
        replicas=int(raw.get("replicas", 1)),
        retention_days=int(raw.get("retention_days", 400)),
        downsample_after_days=int(raw.get("downsample_after_days", 30)),
    )


class TelemetrySink:
    """Writes metric documents to the configured store. Never raises: telemetry must not stop collection."""

    RELOAD_SECONDS = 60
    STATUS_SECONDS = 60

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._store: TelemetryStore | None = None
        self._fingerprint: str | None = None
        self._loaded_at = 0.0
        self._status_at = 0.0
        self._last_ok: bool | None = None

    async def _current(self) -> TelemetryStore | None:
        if time.monotonic() - self._loaded_at < self.RELOAD_SECONDS:
            return self._store
        self._loaded_at = time.monotonic()
        async with self._sessionmaker() as db:
            raw = await load_setting(db, SETTING)
        fingerprint = canonical_json(raw)
        if fingerprint != self._fingerprint:
            if self._store:
                await self._store.aclose()
            config = store_config(raw, secret_box(self._settings)) if raw else None
            self._store = TelemetryStore(config, ca_bundle=self._settings.ca_bundle) if config else None
            self._fingerprint = fingerprint
        return self._store

    async def write(self, documents: list[tuple[str, dict[str, Any]]]) -> None:
        try:
            store = await self._current()
            if store is None:
                return
            result = await store.write(documents)
            await self._status(True, None, result.get("written", 0))
        except Exception as exc:
            log.warning("telemetry.write_failed", error=str(exc))
            await self._status(False, str(exc)[:500], 0)

    async def _status(self, ok: bool, error: str | None, written: int) -> None:
        if ok == self._last_ok and time.monotonic() - self._status_at < self.STATUS_SECONDS:
            return
        self._last_ok, self._status_at = ok, time.monotonic()
        try:
            async with self._sessionmaker() as db:
                await save_setting(
                    db,
                    STATUS,
                    {"ok": ok, "error": error, "written": written, "at": datetime.now(UTC).isoformat()},
                )
                await db.commit()
        except Exception as exc:
            log.warning("telemetry.status_failed", error=str(exc))

    async def aclose(self) -> None:
        if self._store:
            await self._store.aclose()
