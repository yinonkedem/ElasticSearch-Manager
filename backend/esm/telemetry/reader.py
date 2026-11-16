"""Chart data for the API: one telemetry store client, recreated when its settings change."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from esm.catalog.mappings import canonical_json
from esm.clusters import secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.telemetry.config import SETTING, load_setting, store_config
from esm.telemetry.store import TelemetryStore

RANGES = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(days=1),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}

CLUSTER_SERIES = [
    ("store.bytes", "max"),
    ("docs.count", "max"),
    ("indexing.rate", "avg"),
    ("search.rate", "avg"),
    ("jvm.heap_pct_max", "max"),
    ("disk.used_pct_max", "max"),
    ("cpu.pct_max", "max"),
    ("shards.unassigned", "max"),
    ("health.code", "max"),
]
FAMILY_SERIES = [
    ("store.bytes", "max"),
    ("docs.count", "max"),
    ("indexing.rate", "avg"),
    ("search.rate", "avg"),
]


def time_window(range_name: str) -> tuple[datetime, datetime]:
    end = datetime.now(UTC)
    return end - RANGES.get(range_name, RANGES["24h"]), end


class TelemetryReader:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._store: TelemetryStore | None = None
        self._fingerprint: str | None = None

    async def store(self, db: AsyncSession) -> TelemetryStore | None:
        raw = await load_setting(db, SETTING)
        fingerprint = canonical_json(raw)
        if fingerprint != self._fingerprint:
            await self.aclose()
            try:
                config = store_config(raw, secret_box(self._settings)) if raw else None
            except MasterKeyMissing:
                config = None
            self._store = TelemetryStore(config, ca_bundle=self._settings.ca_bundle) if config else None
            self._fingerprint = fingerprint
        return self._store

    async def series(
        self,
        db: AsyncSession,
        stream: str,
        filters: dict[str, str],
        metrics: list[tuple[str, str]],
        range_name: str,
    ) -> dict[str, Any]:
        store = await self.store(db)
        if store is None:
            return {"configured": False}
        start, end = time_window(range_name)
        try:
            return {"configured": True, **await store.series(stream, filters, metrics, start, end)}
        except Exception as exc:
            return {"configured": True, "error": str(exc)[:300]}

    async def sum_series(
        self,
        db: AsyncSession,
        stream: str,
        entities: list[dict[str, str]],
        metrics: list[tuple[str, str]],
        range_name: str,
    ) -> dict[str, Any]:
        store = await self.store(db)
        if store is None:
            return {"configured": False}
        start, end = time_window(range_name)
        try:
            return {"configured": True, **await store.sum_series(stream, entities, metrics, start, end)}
        except Exception as exc:
            return {"configured": True, "error": str(exc)[:300]}

    async def aclose(self) -> None:
        if self._store:
            await self._store.aclose()
            self._store = None
