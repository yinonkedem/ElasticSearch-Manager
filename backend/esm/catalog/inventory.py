"""Turn raw Elasticsearch API answers into the plain inputs of the catalog functions."""

from typing import Any

from esm.catalog.families import DataStreamRef, IndexRef, TemplateRef


def aliases_by_index(cat_aliases: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in cat_aliases:
        out.setdefault(row["index"], []).append(
            {
                "alias": row["alias"],
                "is_write_index": row.get("is_write_index") == "true",
                "filtered": row.get("filter") not in (None, "-"),
            }
        )
    return out


def data_stream_membership(data_streams: list[dict[str, Any]]) -> dict[str, str]:
    """backing index name -> data stream name."""
    return {i["index_name"]: ds["name"] for ds in data_streams for i in ds.get("indices", [])}


def data_stream_refs(data_streams: list[dict[str, Any]]) -> list[DataStreamRef]:
    return [
        DataStreamRef(ds["name"], ds.get("template"), bool(ds.get("hidden")), bool(ds.get("system")))
        for ds in data_streams
    ]


def template_refs(index_templates: dict[str, Any], legacy_templates: dict[str, Any]) -> list[TemplateRef]:
    refs = [
        TemplateRef(name, tuple(t.get("index_patterns", [])), int(t.get("priority") or 0), "data_stream" in t)
        for name, t in index_templates.items()
    ]
    refs += [
        TemplateRef(name, tuple(t.get("index_patterns", [])), int(t.get("order") or 0), legacy=True)
        for name, t in legacy_templates.items()
    ]
    return refs


def index_refs(
    index_versions: dict[str, Any],
    membership: dict[str, str],
    aliases: dict[str, list[dict[str, Any]]],
    hidden: set[str],
) -> list[IndexRef]:
    return [
        IndexRef(
            name=name,
            uuid=meta["settings"]["index"]["uuid"],
            data_stream=membership.get(name),
            aliases=tuple(a["alias"] for a in aliases.get(name, [])),
            hidden=name in hidden,
            system=bool(meta.get("system")),
        )
        for name, meta in index_versions.items()
    ]


def is_hidden(flat_settings: dict[str, Any]) -> bool:
    return str(flat_settings.get("index.hidden", "false")).lower() == "true"


SELECTED_SETTINGS = (
    "index.mode",
    "index.number_of_shards",
    "index.number_of_replicas",
    "index.auto_expand_replicas",
    "index.refresh_interval",
    "index.codec",
    "index.hidden",
    "index.lifecycle.name",
    "index.lifecycle.rollover_alias",
    "index.mapping.total_fields.limit",
    "index.mapping.source.mode",
    "index.routing.allocation.include._tier_preference",
    "index.blocks.read_only",
    "index.blocks.read_only_allow_delete",
    "index.blocks.write",
    "index.store.type",  # "snapshot": a searchable snapshot
    "index.frozen",  # 7.x frozen indices
    "index.time_series.start_time",
    "index.time_series.end_time",
    "index.version.created",
    "index.creation_date",
)


def selected_settings(flat_settings: dict[str, Any]) -> dict[str, Any]:
    """The settings worth keeping and watching for changes (the full set is mostly defaults)."""
    return {k: flat_settings[k] for k in SELECTED_SETTINGS if k in flat_settings}
