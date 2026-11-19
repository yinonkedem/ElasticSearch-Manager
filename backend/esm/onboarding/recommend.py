"""The setup ES Manager recommends for each dataset of a request, on one target cluster.

Every choice comes with its reason (`notes`), so the DBA can review it and override it.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from esm.i18n import N_, t
from esm.onboarding.form import Dataset, FieldSpec
from esm.onboarding.sizing import Sizing, size

DATA_STREAM_TYPE = {"logs": "logs", "events": "logs", "traces": "traces", "metrics": "metrics"}
NUMERIC = frozenset({"long", "integer", "double", "float", "scaled_float"})
TEXT = frozenset({"text", "match_only_text", "wildcard"})
CONTAINERS = frozenset({"object", "nested"})
NOT_DISPLAY_ONLY = TEXT | CONTAINERS | {"dense_vector", "flattened", "geo_point"}
DYNAMIC = {"fixed": "strict", "evolving": "true", "free": "false"}
DATA_ROLES = frozenset({"data", "data_hot", "data_content"})
LOW_WATERMARK = 0.85
DEFAULT_MAX_SHARDS_PER_NODE = 1000
TEMPLATE_PRIORITY = 500  # well above Elastic's built-in templates (logs-*-*, metrics-*-*: 100)
SYNTHETIC_SOURCE_LICENSES = frozenset({"enterprise", "trial"})
STRINGS_AS_KEYWORD = {
    "strings_as_keyword": {
        "match_mapping_type": "string",
        "mapping": {"type": "keyword", "ignore_above": 1024},
    }
}
DYNAMIC_NOTES = {
    "strict": N_("dynamic strict: a document with a field the mapping lacks is rejected (fixed schema)."),
    "true": N_("dynamic true: new fields are added as they come (text as keyword), up to the field limit."),
    "false": N_("dynamic false: unknown fields are kept but not searchable, so the mapping cannot grow."),
}


class DatasetOverrides(BaseModel):
    """What the DBA changed for one dataset; anything left empty follows the recommendation."""

    index_mode: Literal["standard", "logsdb", "time_series"] | None = None
    primaries: int | None = Field(default=None, ge=1, le=128)
    replicas: int | None = Field(default=None, ge=0, le=5)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    hot_days: int | None = Field(default=None, ge=1, le=3650)
    dynamic: Literal["strict", "true", "false"] | None = None


class Overrides(BaseModel):
    datasets: dict[str, DatasetOverrides] = Field(default_factory=dict)
    key_expiration_days: int = Field(default=365, ge=1, le=3650)
    template_priority: int = Field(default=TEMPLATE_PRIORITY, ge=101, le=10_000)


@dataclass(frozen=True)
class ClusterFacts:
    id: int
    name: str
    version: tuple[int, int, int]
    license: str | None
    hot_nodes: int
    warm: bool
    free_disk_gb: float  # until the low watermark, on the nodes that take new data
    shard_headroom: int
    environment: str = "default"  # the cluster's environment: the data stream namespace

    @property
    def synthetic_source(self) -> bool:
        return (self.license or "").lower() in SYNTHETIC_SOURCE_LICENSES


def cluster_facts(
    cluster_id: int,
    name: str,
    version: tuple[int, int, int],
    license: str | None,
    nodes: list[tuple[list[str], dict[str, Any]]],  # (roles, stats) per node
    max_shards_per_node: int | None,
    environment: str = "default",
) -> ClusterFacts:
    hot = [stats for roles, stats in nodes if DATA_ROLES & set(roles)]
    data = [roles for roles, _ in nodes if any(r.startswith("data") and r != "data_frozen" for r in roles)]
    free = 0.0
    for stats in hot:
        total, available = stats.get("disk_total"), stats.get("disk_available")
        if total and available is not None:
            free += max(0.0, total * LOW_WATERMARK - (total - available))
    used_shards = sum(int(stats.get("shards") or 0) for _, stats in nodes)
    limit = (max_shards_per_node or DEFAULT_MAX_SHARDS_PER_NODE) * max(len(data), 1)
    return ClusterFacts(
        id=cluster_id,
        name=name,
        version=version,
        license=license,
        hot_nodes=len(hot),
        warm=any("data_warm" in roles for roles, _ in nodes),
        free_disk_gb=round(free / 1e9, 1),
        shard_headroom=max(limit - used_shards, 0),
        environment=environment,
    )


@dataclass
class DatasetSetup:
    dataset: str
    kind: str  # data_stream | index
    name: str  # what applications write to and read from: the data stream, or the alias
    first_index: str | None  # an index behind an alias: its first index
    template: str
    patterns: list[str]
    index_mode: str
    dynamic: str
    mapping: dict[str, Any]
    settings: dict[str, Any]
    lifecycle_policy: str | None
    lifecycle: dict[str, Any] | None
    pipeline_name: str | None
    pipeline: dict[str, Any] | None
    sizing: Sizing
    notes: list[str] = field(default_factory=list)


def names(project: str, dataset: Dataset, environment: str) -> tuple[str, str, str | None]:
    """(data stream or alias, template name, first index) following Elastic's naming scheme."""
    template = f"{project}.{dataset.name}"
    if dataset.time_based:
        namespace = (environment or "default").lower().replace("-", "_")
        stream = (
            f"{DATA_STREAM_TYPE[dataset.use_case]}-{project.replace('-', '_')}.{dataset.name}-{namespace}"
        )
        return stream, template, None
    alias = f"{project}-{dataset.name.replace('_', '-')}"
    return alias, template, f"{alias}-v1"


def _leaf(spec: FieldSpec, mode: str) -> dict[str, Any]:
    kind = spec.type
    mapping: dict[str, Any]
    if kind == "keyword":
        mapping = {"type": "keyword", "ignore_above": 1024}
    elif kind == "text":
        mapping = {"type": "text"}
        if spec.use == "both":
            mapping["fields"] = {"keyword": {"type": "keyword", "ignore_above": 256}}
    elif kind == "scaled_float":
        mapping = {"type": "scaled_float", "scaling_factor": 100}
    elif kind == "dense_vector":
        mapping = {"type": "dense_vector", "dims": spec.dims or 384, "index": True, "similarity": "cosine"}
    else:
        mapping = {"type": kind}
    if spec.use == "display" and kind not in NOT_DISPLAY_ONLY:
        mapping["index"] = False  # kept and shown, never searched
        if mode == "standard":
            mapping["doc_values"] = False  # (logsdb and time_series rebuild _source from doc values)
    if mode == "time_series":
        if spec.dimension and kind == "keyword":
            mapping["time_series_dimension"] = True
            mapping.pop("ignore_above", None)
        elif kind in NUMERIC and spec.use != "display":
            mapping["time_series_metric"] = "gauge"
    return mapping


def build_mapping(dataset: Dataset, mode: str, dynamic: str, meta: dict[str, Any]) -> dict[str, Any]:
    root: dict[str, Any] = {"_meta": meta, "dynamic": dynamic}
    if dynamic == "true":
        root["dynamic_templates"] = [STRINGS_AS_KEYWORD]
    properties: dict[str, Any] = {}
    root["properties"] = properties
    fields = {f.path: f for f in dataset.fields}
    if dataset.time_based:  # data streams need @timestamp as a date
        fields["@timestamp"] = FieldSpec(path="@timestamp", type="date")
    for spec in sorted(fields.values(), key=lambda f: f.path):
        level = properties
        parts = spec.path.split(".")
        for part in parts[:-1]:  # parents are objects, also when the team did not list them
            parent = level.setdefault(part, {"properties": {}})
            if "properties" not in parent:  # a value (or flattened) field holds no sub-fields
                break
            level = parent["properties"]
        else:
            leaf = parts[-1]
            if spec.type in CONTAINERS:
                node = level.setdefault(leaf, {"properties": {}})
                if spec.type == "nested" and "properties" in node:
                    node["type"] = "nested"
            elif leaf not in level:
                level[leaf] = _leaf(spec, mode)
    return root


def timestamp_formats(dataset: Dataset) -> list[str]:
    """Formats of the team's own time field, judged from the sample."""
    value: Any = None
    if dataset.sample:
        try:
            value = json.loads(dataset.sample)
            for part in dataset.timestamp_field.split("."):
                value = value.get(part) if isinstance(value, dict) else None
        except ValueError:
            value = None
    if isinstance(value, int | float) and not isinstance(value, bool):
        return ["UNIX_MS"] if value > 1e11 else ["UNIX"]
    return ["ISO8601", "UNIX_MS"]


def _index_mode(dataset: Dataset, facts: ClusterFacts, notes: list[str]) -> str:
    if not dataset.time_based:
        return "standard"
    if dataset.use_case in ("logs", "events", "traces"):
        if facts.version >= (8, 17, 0):
            notes.append(t("logsdb: log data sorted and compressed for much less disk, and faster queries."))
            return "logsdb"
        notes.append(t("Standard mode: logsdb needs Elasticsearch 8.17 or newer on this cluster."))
        return "standard"
    if dataset.use_case == "metrics":
        if not any(f.dimension for f in dataset.fields):
            notes.append(
                t("Standard mode: a time series data stream needs dimension fields (which name a series).")
            )
        elif facts.version < (8, 7, 0):
            notes.append(t("Standard mode: time series data streams need Elasticsearch 8.7 or newer."))
        else:
            notes.append(
                t("time_series (TSDS): metrics stored by series, much smaller, ready for downsampling.")
            )
            return "time_series"
    return "standard"


def _valid_mode(mode: str, dataset: Dataset, facts: ClusterFacts, notes: list[str]) -> str:
    """The DBA's index mode, unless the dataset or the cluster cannot take it."""
    if mode == "standard":
        return mode
    if not dataset.time_based:
        notes.append(t("{mode} is for time series data: kept standard.", mode=mode))
        return "standard"
    if mode == "logsdb" and facts.version < (8, 17, 0):
        notes.append(t("logsdb needs Elasticsearch 8.17 or newer: kept standard."))
        return "standard"
    if mode == "time_series" and (facts.version < (8, 7, 0) or not any(f.dimension for f in dataset.fields)):
        notes.append(t("time_series needs Elasticsearch 8.7 or newer and dimension fields: kept standard."))
        return "standard"
    return mode


def _structure_note(dataset: Dataset) -> str:
    if dataset.updates:
        return t(
            "An index behind an alias: documents are changed or deleted by id, which data streams do not "
            "allow. Applications use the alias, so the index can later be reindexed (…-v2) unnoticed."
        )
    if not dataset.time_based:
        return t("An index behind an alias: the data is not a time series, so it does not roll over.")
    return t("A data stream: append-only time series that rolls over to new backing indices by itself.")


def _lifecycle(
    dataset: Dataset,
    sizing: Sizing,
    hot_days: int,
    facts: ClusterFacts,
    meta: dict[str, Any],
    notes: list[str],
) -> dict[str, Any]:
    phases: dict[str, Any] = {
        "hot": {
            "min_age": "0ms",
            "actions": {
                "rollover": {
                    "max_primary_shard_size": sizing.rollover_max_primary_size,
                    "max_age": sizing.rollover_max_age,
                },
                "set_priority": {"priority": 100},
            },
        },
        "delete": {"min_age": f"{dataset.retention_days}d", "actions": {"delete": {}}},
    }
    if facts.warm and hot_days and hot_days < dataset.retention_days:
        phases["warm"] = {
            "min_age": f"{hot_days}d",
            "actions": {"set_priority": {"priority": 50}, "forcemerge": {"max_num_segments": 1}},
        }
        notes.append(
            t(
                "Moves to the warm tier {hot_days} days after rollover (the cluster has warm nodes).",
                hot_days=hot_days,
            ),
        )
    return {"phases": phases, "_meta": meta}


def recommend(
    project: str,
    dataset: Dataset,
    *,
    request_number: str,
    facts: ClusterFacts,
    overrides: DatasetOverrides | None = None,
) -> DatasetSetup:
    over = overrides or DatasetOverrides()
    notes: list[str] = []
    name, template, first_index = names(project, dataset, facts.environment)
    if over.retention_days:
        dataset = dataset.model_copy(update={"retention_days": over.retention_days})
    if over.index_mode:
        mode = _valid_mode(over.index_mode, dataset, facts, notes)
    else:
        mode = _index_mode(dataset, facts, notes)
    if mode in ("logsdb", "time_series") and not facts.synthetic_source:
        notes.append(
            t(
                "Without an Enterprise license, {mode} keeps a stored _source: still smaller than standard, "
                "but the biggest saving (synthetic _source) needs Enterprise.",
                mode=mode,
            )
        )
    if mode == "time_series":
        notes.append(
            t(
                "A time series data stream accepts documents from about the last 2 hours "
                "(index.look_back_time): older data, such as a backfill, needs a separate load."
            )
        )
    notes.append(_structure_note(dataset))

    if over.replicas is not None:
        replicas = over.replicas
    else:
        replicas = 0 if facts.hot_nodes < 2 else 1
        notes.append(
            t("No replica: the cluster has a single data node, where a replica could never be placed.")
            if facts.hot_nodes < 2
            else t(
                "One replica: a copy on another node, so losing a node loses neither data nor availability.",
            )
        )
    sizing = size(dataset, mode, replicas, facts.hot_nodes, facts.synthetic_source, over.primaries)
    meta = {"managed_by": "esm", "project": project, "request_id": request_number}

    settings: dict[str, Any] = {
        "index.number_of_shards": sizing.primaries,
        "index.number_of_replicas": sizing.replicas,
    }
    if mode != "standard":
        settings["index.mode"] = mode
    if mode == "time_series":
        settings["index.routing_path"] = sorted(f.path for f in dataset.fields if f.dimension)
    if (dataset.peak_docs_per_second or 0) >= 5000 or dataset.latency == "batch":
        settings["index.refresh_interval"] = "30s"
        notes.append(t("Refresh every 30 s: heavy writes are faster when new data shows a little later."))
    if mode == "standard" and dataset.time_based and dataset.retention_days > 7:
        settings["index.codec"] = "best_compression"
    if len(dataset.fields) > 800:
        settings["index.mapping.total_fields.limit"] = (len(dataset.fields) * 13 // 1000 + 1) * 100

    pipeline_name = pipeline = None
    if dataset.time_based and dataset.timestamp_field != "@timestamp":
        pipeline_name = f"{template}@pipeline"
        formats = timestamp_formats(dataset)
        date = {"field": dataset.timestamp_field, "target_field": "@timestamp", "formats": formats}
        pipeline = {
            "description": f"{template}: @timestamp from {dataset.timestamp_field} (ES Manager)",
            "processors": [{"date": date}],
            "_meta": meta,
        }
        settings["index.default_pipeline"] = pipeline_name
        notes.append(
            t(
                "A pipeline copies {timestamp_field} into @timestamp ({formats}): data streams need "
                "@timestamp.",
                timestamp_field=dataset.timestamp_field,
                formats=", ".join(formats),
            )
        )

    lifecycle_policy = lifecycle = None
    if dataset.time_based:
        lifecycle_policy = f"{template}-lifecycle"
        settings["index.lifecycle.name"] = lifecycle_policy
        lifecycle = _lifecycle(dataset, sizing, over.hot_days or dataset.hot_days or 0, facts, meta, notes)

    dynamic = over.dynamic or DYNAMIC[dataset.schema_stability]
    notes.append(t(DYNAMIC_NOTES[dynamic]))
    return DatasetSetup(
        dataset=dataset.name,
        kind="data_stream" if dataset.time_based else "index",
        name=name,
        first_index=first_index,
        template=template,
        patterns=[name] if dataset.time_based else [f"{name}-v*"],
        index_mode=mode,
        dynamic=dynamic,
        mapping=build_mapping(dataset, mode, dynamic, meta),
        settings=settings,
        lifecycle_policy=lifecycle_policy,
        lifecycle=lifecycle,
        pipeline_name=pipeline_name,
        pipeline=pipeline,
        sizing=sizing,
        notes=notes,
    )


@dataclass
class Fit:
    cluster_id: int
    cluster: str
    level: str  # good | tight | full
    disk_needed_gb: float
    free_disk_gb: float
    shards_needed: int
    shard_headroom: int
    reasons: list[str] = field(default_factory=list)


def capacity_fit(facts: ClusterFacts, setups: list[DatasetSetup]) -> Fit:
    disk = round(sum(s.sizing.disk_gb for s in setups), 1)
    shards = sum(s.sizing.shards for s in setups)
    reasons: list[str] = []
    ratio = max(
        disk / facts.free_disk_gb if facts.free_disk_gb else (2.0 if disk else 0.0),
        shards / facts.shard_headroom if facts.shard_headroom else 2.0,
    )
    if disk > facts.free_disk_gb:
        reasons.append(
            t(
                "needs {disk} GB of disk; {free_disk_gb} GB free below the 85% watermark",
                disk=disk,
                free_disk_gb=facts.free_disk_gb,
            ),
        )
    if shards > facts.shard_headroom:
        reasons.append(
            t(
                "needs {shards} shards; room for {shard_headroom}",
                shards=shards,
                shard_headroom=facts.shard_headroom,
            ),
        )
    level = "good" if ratio < 0.5 else "tight" if ratio <= 1 else "full"
    return Fit(facts.id, facts.name, level, disk, facts.free_disk_gb, shards, facts.shard_headroom, reasons)
