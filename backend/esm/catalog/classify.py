"""What kind of data an index holds, from its settings, name and mapping (never from document contents)."""

from dataclasses import dataclass

from esm.catalog.mappings import Field

DATA_STREAM_TYPES = frozenset({"logs", "metrics", "traces", "synthetics", "profiling"})
NUMERIC = frozenset(
    {"long", "integer", "short", "byte", "double", "float", "half_float", "scaled_float", "unsigned_long"}
)
VECTOR = frozenset({"dense_vector", "sparse_vector", "semantic_text", "rank_vectors"})
TEXT = frozenset({"text", "match_only_text"})
TIME_FIELD_NAMES = ("@timestamp", "timestamp", "event.created")
LOG_MARKERS = ("message", "log.level", "event.original")

# Content profiles shown as tags in the catalog.
PROFILES = ("logs", "metrics", "traces", "events", "vector", "geo", "search", "entity", "unknown")


@dataclass(frozen=True)
class DataStreamName:
    type: str
    dataset: str
    namespace: str


def parse_data_stream_name(name: str) -> DataStreamName | None:
    """Elastic's naming scheme <type>-<dataset>-<namespace>, e.g. logs-nginx.access-prod."""
    parts = name.lstrip(".").split("-")
    if len(parts) == 3 and parts[0] in DATA_STREAM_TYPES and all(parts):
        return DataStreamName(*parts)
    return None


def time_field(fields: list[Field]) -> str | None:
    types = {f.path: f.type for f in fields}
    for name in TIME_FIELD_NAMES:
        if types.get(name) in ("date", "date_nanos"):
            return name
    return None


def content_profile(fields: list[Field], index_mode: str = "standard", ds_type: str | None = None) -> str:
    types = {f.path: f.type for f in fields}
    leaves = [f for f in fields if f.is_leaf and not f.type.startswith("runtime:")]
    has_time = time_field(fields) is not None

    if any(t in VECTOR for t in types.values()):
        return "vector"
    if (
        index_mode == "time_series"
        or ds_type == "metrics"
        or any("time_series_metric" in f.params for f in fields)
    ):
        return "metrics"
    if ds_type == "traces" or ("trace.id" in types and ("span.id" in types or "transaction.id" in types)):
        return "traces"
    if (
        ds_type == "logs"
        or index_mode == "logsdb"
        or (has_time and (any(m in types for m in LOG_MARKERS) or any(p.startswith("log.") for p in types)))
    ):
        return "logs"
    if has_time:
        numeric = [f for f in leaves if f.type in NUMERIC]
        if len(numeric) >= 3 and len(numeric) >= 0.6 * max(len(leaves) - 1, 1):
            return "metrics"
        return "events"
    if any(t in ("geo_point", "geo_shape") for t in types.values()):
        return "geo"
    if any(f.type in TEXT for f in leaves):
        return "search"
    if leaves:
        return "entity"
    return "unknown"
