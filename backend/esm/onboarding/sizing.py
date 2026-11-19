"""How much disk and how many shards a dataset needs, and when its indices should roll over."""

import math
from dataclasses import dataclass, field

from esm.i18n import t
from esm.onboarding.form import Dataset

# Primary storage per byte of JSON sent: estimates from Elastic's published savings per index mode.
# logsdb and time_series save the most with synthetic _source, which needs an Enterprise license;
# without it they keep a stored _source.
STORAGE_FACTOR = {"standard": 1.1, "logsdb": 0.4, "time_series": 0.3}
STORED_SOURCE_FACTOR = {"standard": 1.1, "logsdb": 0.75, "time_series": 0.6}
DEFAULT_DOC_BYTES = 1000
# Plan disks to stay well under Elasticsearch's 85% low watermark.
DISK_FILL = 0.75
SHARD_GB = {"time_based": 50, "other": 30}
DOCS_PER_SECOND_PER_SHARD = 20_000


@dataclass
class Sizing:
    raw_gb_per_day: float | None  # time series: what the team sends per day
    primary_gb_per_day: float | None
    storage_factor: float
    primary_gb: float  # what is kept (one copy), with a year of growth
    total_gb: float  # with replicas
    disk_gb: float  # free disk to plan for
    primaries: int
    replicas: int
    rollover_max_age: str | None
    rollover_max_primary_size: str | None
    shards: int  # shards kept at a time (all copies)
    notes: list[str] = field(default_factory=list)


def _round(value: float) -> float:
    return round(value, 3 if value < 1 else 1)


def storage_factor(mode: str, synthetic_source: bool) -> float:
    table = STORAGE_FACTOR if synthetic_source else STORED_SOURCE_FACTOR
    return table.get(mode, STORAGE_FACTOR["standard"])


def size(
    dataset: Dataset,
    mode: str,
    replicas: int,
    hot_nodes: int,
    synthetic_source: bool = True,
    primaries: int | None = None,
) -> Sizing:
    notes: list[str] = []
    doc_bytes = dataset.avg_doc_bytes
    if not doc_bytes:
        doc_bytes = DEFAULT_DOC_BYTES
        notes.append(t("No sample document: assumed 1 KB per document."))
    factor = storage_factor(mode, synthetic_source)
    growth = 1 + dataset.growth_pct / 100
    nodes = max(hot_nodes, 1)

    if dataset.time_based:
        raw_day = dataset.gb_per_day if dataset.gb_per_day else (dataset.docs_per_day or 0) * doc_bytes / 1e9
        primary_day = raw_day * factor
        by_size = math.ceil(primary_day / SHARD_GB["time_based"]) if primary_day else 1
        by_rate = math.ceil((dataset.peak_docs_per_second or 0) / DOCS_PER_SECOND_PER_SHARD)
        primaries = primaries or min(max(by_size, by_rate, 1), nodes)
        max_age = "1d" if primary_day >= 1 else "7d" if primary_day * 7 >= 1 else "30d"
        age_days = int(max_age[:-1])
        # A generation ends at max_age, or sooner when its primaries reach the size limit.
        generation_days = (
            min(age_days, SHARD_GB["time_based"] * primaries / primary_day) if primary_day else age_days
        )
        # Deletion counts from rollover, so the oldest data is one generation older than the retention.
        kept_days = dataset.retention_days + generation_days
        primary = primary_day * kept_days * growth
        generations = math.ceil(dataset.retention_days / generation_days) + 1
        total = primary * (1 + replicas)
        notes.append(
            t(
                "Rolls over at {time_based} GB per primary shard or after {max_age}, and deletes an index "
                "{retention_days} days after it rolled over: data is kept up to {kept_days} days.",
                time_based=SHARD_GB["time_based"],
                max_age=max_age,
                retention_days=dataset.retention_days,
                kept_days=math.ceil(kept_days),
            )
        )
        return Sizing(
            raw_gb_per_day=_round(raw_day),
            primary_gb_per_day=_round(primary_day),
            storage_factor=factor,
            primary_gb=_round(primary),
            total_gb=_round(total),
            disk_gb=_round(total / DISK_FILL),
            primaries=primaries,
            replicas=replicas,
            rollover_max_age=max_age,
            rollover_max_primary_size=f"{SHARD_GB['time_based']}gb",
            shards=generations * primaries * (1 + replicas),
            notes=notes,
        )

    raw = dataset.total_gb if dataset.total_gb else (dataset.total_docs or 0) * doc_bytes / 1e9
    primary = raw * factor * growth
    primaries = primaries or max(math.ceil(primary / SHARD_GB["other"]), 1)
    total = primary * (1 + replicas)
    notes.append(
        t(
            "Up to {other} GB per primary shard keeps searches fast and recovery quick.",
            other=SHARD_GB["other"],
        ),
    )
    if primaries > nodes:
        notes.append(
            t(
                "{primaries} primary shards on {nodes} data nodes: needed for the size, spread evenly.",
                primaries=primaries,
                nodes=nodes,
            ),
        )
    return Sizing(
        raw_gb_per_day=None,
        primary_gb_per_day=None,
        storage_factor=factor,
        primary_gb=_round(primary),
        total_gb=_round(total),
        disk_gb=_round(total / DISK_FILL),
        primaries=primaries,
        replicas=replicas,
        rollover_max_age=None,
        rollover_max_primary_size=None,
        shards=primaries * (1 + replicas),
        notes=notes,
    )
