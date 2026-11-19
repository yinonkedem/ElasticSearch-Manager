"""Index modes and structure: logs in daily indices, and data streams logsdb or TSDS would make smaller."""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_family
from esm.advisor.rule import INFO, Finding, rule
from esm.advisor.rules.common import commented, request, requests, size
from esm.i18n import N_, Msg, T
from esm.onboarding.sizing import storage_factor

LOGSDB_SINCE = (8, 17, 0)
TSDS_SINCE = (8, 7, 0)
# Synthetic _source (the biggest saving of logsdb and TSDS) needs one of these licenses.
SYNTHETIC_SOURCE = ("enterprise", "trial")


@rule(
    "modes.logs_in_indices",
    "modes",
    N_("Logs in daily or single indices"),
    N_(
        "Data streams roll over by size and age, delete by lifecycle, and accept appends only: the right "
        "shape for "
        "logs. Daily indices give uneven shard sizes and many small shards."
    ),
)
def logs_in_indices(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for family in facts.families:
        if not user_family(family) or family.content != "logs" or family.kind == "data_stream":
            continue
        yield Finding(
            rule="modes.logs_in_indices",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=INFO,
            title=T(
                "{pattern}: logs in {count} {kind} index(es)",
                pattern=family.name,
                count=family.index_count,
                kind=family.kind,
            ),
            detail=T(
                "Send new logs to a data stream (logs-<dataset>-<namespace>): Elasticsearch's logs "
                "templates and "
                "lifecycle apply by themselves. Requests in ES Manager set this up."
            ),
            evidence={"kind": family.kind, "indices": family.index_count},
        )


def _saving(facts: ClusterFacts, mode: str, primary_bytes: int) -> tuple[float, Msg]:
    synthetic = (facts.cluster.license_type or "").lower() in SYNTHETIC_SOURCE
    now, then = storage_factor("standard", synthetic), storage_factor(mode, synthetic)
    fraction = max(0.0, 1 - then / now)
    return fraction, T(
        "about {share:.0%} less disk (about {size} today)",
        share=fraction,
        size=size(primary_bytes * fraction),
    )


@rule(
    "modes.logsdb",
    "modes",
    N_("Logs that logsdb would shrink"),
    N_(
        "logsdb (Elasticsearch 8.17 and later) sorts and compresses logs far better than the standard mode. "
        "With "
        "an Enterprise license, synthetic _source saves even more."
    ),
)
def logsdb(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if facts.version < LOGSDB_SINCE:
        return
    for family in facts.families:
        if not user_family(family) or family.kind != "data_stream":
            continue
        if family.ds_type != "logs" and family.content != "logs":
            continue
        if family.index_mode not in (None, "standard"):
            continue
        fraction, saving = _saving(facts, "logsdb", family.pri_store_bytes)
        yield Finding(
            rule="modes.logsdb",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=INFO,
            title=T(
                "{pattern}: standard mode; logsdb would take {share:.0%} less disk",
                pattern=family.name,
                share=fraction,
            ),
            detail=T(
                "{saving}. New backing indices take the mode after a rollover; old ones keep theirs.",
                saving=saving,
            ),
            evidence={"primary_bytes": family.pri_store_bytes, "saving": round(fraction, 2)},
            fix=requests(
                commented(
                    T(
                        '# In the index template ({template}): "index.mode": "logsdb"',
                        template=family.template or T("its template"),
                    ),
                    request("GET", f"_index_template/{family.template or ''}"),
                ),
                request("POST", f"{family.name}/_rollover"),
            ),
        )


@rule(
    "modes.tsds",
    "modes",
    N_("Metrics that a time series data stream would shrink"),
    N_(
        "Time series data streams (TSDS, Elasticsearch 8.7 and later) store metrics in a fraction of the "
        "space and "
        "downsample old data. They need the fields that identify a series marked as dimensions."
    ),
)
def tsds(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if facts.version < TSDS_SINCE:
        return
    for family in facts.families:
        if not user_family(family) or family.kind != "data_stream" or family.index_mode == "time_series":
            continue
        if family.ds_type != "metrics" and family.content != "metrics":
            continue
        fraction, saving = _saving(facts, "time_series", family.pri_store_bytes)
        yield Finding(
            rule="modes.tsds",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=INFO,
            title=T(
                "{pattern}: metrics in standard mode; TSDS would take {share:.0%} less disk",
                pattern=family.name,
                share=fraction,
            ),
            detail=T(
                "{saving}. Mark the series' identifying fields time_series_dimension: true, set index.mode: "
                "time_series and index.routing_path in the template, then roll over.",
                saving=saving,
            ),
            evidence={"primary_bytes": family.pri_store_bytes, "saving": round(fraction, 2)},
        )
