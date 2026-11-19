"""Lifecycle: time-based data that is never deleted, lifecycle errors, data kept past what a team declared,
and rollovers that stopped."""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_family
from esm.advisor.rule import INFO, WARNING, Finding, rule
from esm.advisor.rules.common import GB, age_days, commented, days, newest, request, requests, seconds, size
from esm.db.models import EsFamily
from esm.i18n import N_, Join, Msg, T

TIME_BASED_KINDS = ("data_stream", "rollover", "dated")
TIME_BASED_CONTENT = ("logs", "metrics", "events", "traces")


def time_based(family: EsFamily) -> bool:
    if family.kind in TIME_BASED_KINDS:
        return True
    return family.kind == "template" and family.index_count >= 2 and family.content in TIME_BASED_CONTENT


def _policy(facts: ClusterFacts, name: str | None) -> dict[str, Any] | None:
    row = next((o for o in facts.objects.get("ilm_policy", []) if o.name == name), None) if name else None
    if row is None:
        return None
    policy: dict[str, Any] = row.body.get("policy", row.body)
    return policy


def _deletes(policy: dict[str, Any] | None) -> bool:
    phases = (policy or {}).get("phases") or {}
    return any("delete" in ((phase or {}).get("actions") or {}) for phase in phases.values())


@rule(
    "lifecycle.missing",
    "lifecycle",
    N_("Time-based data never deleted"),
    N_(
        "Logs, metrics and other time-based data grow every day. Without a lifecycle that deletes old data, "
        "the "
        "pattern grows until the disk fills (Elasticsearch then blocks writes)."
    ),
    warn_gb=1.0,
    warn_indices=30,
)
def missing_lifecycle(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for family in facts.families:
        if not user_family(family) or not time_based(family):
            continue
        stream = facts.data_streams.get(family.name) if family.kind == "data_stream" else None
        dsl = (stream.lifecycle or {}) if stream else {}
        if dsl.get("enabled") and dsl.get("data_retention"):
            continue  # the data stream lifecycle deletes after its retention
        policy = _policy(facts, family.lifecycle_policy)
        if family.lifecycle_policy and _deletes(policy):
            continue
        oldest = age_days(family.oldest_created_at, facts.now)
        if family.lifecycle_policy:
            title = T(
                "{pattern}: lifecycle policy {policy} never deletes",
                pattern=family.name,
                policy=family.lifecycle_policy,
            )
            why = T("Its policy {policy} has no delete phase", policy=family.lifecycle_policy)
        else:
            title = T("{pattern}: no lifecycle", pattern=family.name)
            why = T("No lifecycle policy or data stream lifecycle deletes its old data")
        fix_parts = []
        if family.kind == "data_stream" and not family.lifecycle_policy:
            fix_parts.append(
                commented(
                    T("# Keep 30 days (data stream lifecycle)"),
                    request("PUT", f"_data_stream/{family.name}/_lifecycle", {"data_retention": "30d"}),
                )
            )
        else:
            name = f"{family.name.rstrip('-*')}-lifecycle"
            rollover = (
                {"rollover": {"max_primary_shard_size": "50gb", "max_age": "7d"}}
                if family.kind in ("data_stream", "rollover")
                else {}
            )
            fix_parts.append(
                commented(
                    T("# Delete 30 days after rollover (or creation, for daily indices)"),
                    request(
                        "PUT",
                        f"_ilm/policy/{name}",
                        {
                            "policy": {
                                "phases": {
                                    "hot": {"actions": rollover},
                                    "delete": {"min_age": "30d", "actions": {"delete": {}}},
                                }
                            }
                        },
                    ),
                )
            )
            fix_parts.append(
                commented(
                    T(
                        "# Then set it in the template ({template}) for new indices, and on the existing "
                        "ones",
                        template=family.template or T("<the index template>"),
                    ),
                    request("PUT", f"{family.pattern}/_settings", {"index.lifecycle.name": name}),
                )
            )
        yield Finding(
            rule="lifecycle.missing",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            # Small and few: worth fixing, not yet urgent.
            severity=WARNING
            if family.store_bytes >= values["warn_gb"] * GB or family.index_count >= values["warn_indices"]
            else INFO,
            title=title,
            detail=(
                T(
                    "{why}: {count} index(es), {size}, the oldest {age} old.",
                    why=why,
                    count=family.index_count,
                    size=size(family.store_bytes),
                    age=days(oldest),
                )
                if oldest is not None
                else T(
                    "{why}: {count} index(es), {size}.",
                    why=why,
                    count=family.index_count,
                    size=size(family.store_bytes),
                )
            ),
            evidence={
                "indices": family.index_count,
                "bytes": family.store_bytes,
                "policy": family.lifecycle_policy,
                "oldest_days": round(oldest, 1) if oldest is not None else None,
            },
            fix=requests(*fix_parts),
            fix_note=T("Choose the retention the team needs; 30 days is an example."),
        )


@rule(
    "lifecycle.error",
    "lifecycle",
    N_("Lifecycle errors"),
    N_(
        "An index in a lifecycle error stays where it is: no rollover, no deletion, until the cause is "
        "fixed and "
        "the step is retried."
    ),
)
def lifecycle_errors(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    failing: dict[str, list[tuple[str, str]]] = {}
    for index in facts.indices:
        if index.lifecycle_error:
            failing.setdefault(index.family_key or f"idx:{index.name}", []).append(
                (index.name, index.lifecycle_error)
            )
    for key, errors in failing.items():
        family = facts.family(key)
        first_index, first_error = errors[0]
        yield Finding(
            rule="lifecycle.error",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=key,
            family_key=key,
            project_id=family.project_id if family else None,
            severity=WARNING,
            title=T(
                "{pattern}: lifecycle error on {count} index(es)",
                pattern=family.name if family else first_index,
                count=len(errors),
            ),
            detail=f"{first_index}: {first_error}",
            evidence={"indices": [name for name, _ in errors], "error": first_error},
            fix=requests(
                request("GET", f"{first_index}/_ilm/explain"), request("POST", f"{first_index}/_ilm/retry")
            ),
            fix_note=T("Fix the cause first (for example a missing rollover alias), then retry the step."),
        )


@rule(
    "lifecycle.retention",
    "lifecycle",
    N_("Data kept longer than declared"),
    N_(
        "The team declared how long this data is kept (its onboarding request). Older data costs disk and "
        "may "
        "break data protection rules."
    ),
    slack_days=7,
)
def retention(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for commitment in facts.commitments:
        family = facts.family(commitment.family_key)
        oldest = age_days(family.oldest_created_at, facts.now) if family else None
        declared = commitment.dataset.retention_days
        if family is None or oldest is None or oldest <= declared + values["slack_days"]:
            continue
        yield Finding(
            rule="lifecycle.retention",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id or commitment.project_id,
            severity=WARNING,
            title=T(
                "{pattern}: data from {age} ago, {declared} declared",
                pattern=family.name,
                age=days(oldest),
                declared=days(declared),
            ),
            detail=T(
                "Request {request} declared {declared} for dataset {dataset}; the oldest index is {age} "
                "old. Check "
                "its lifecycle policy ({policy}).",
                request=commitment.request,
                declared=days(declared),
                dataset=commitment.dataset.name,
                age=days(oldest),
                policy=family.lifecycle_policy or T("none"),
            ),
            evidence={
                "declared_days": declared,
                "oldest_days": round(oldest, 1),
                "request": commitment.request,
            },
            fix=request("GET", f"{family.pattern}/_ilm/explain?only_errors=false"),
        )


@rule(
    "lifecycle.rollover_stuck",
    "lifecycle",
    N_("Rollover stopped"),
    N_(
        "The index being written to is much older (or bigger) than its policy allows: the rollover is not "
        "happening, so the index keeps growing."
    ),
    age_factor=3.0,
    size_factor=1.5,
)
def rollover_stuck(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    members = facts.family_indices()
    for family in facts.families:
        if (
            family.kind not in ("data_stream", "rollover")
            or not family.lifecycle_policy
            or not user_family(family)
            or family.lifecycle_errors  # the lifecycle error is the cause, and has its own finding
        ):
            continue
        rollover = (
            ((_policy(facts, family.lifecycle_policy) or {}).get("phases") or {}).get("hot") or {}
        ).get("actions", {}).get("rollover") or {}
        writing = newest(members.get(family.key, []))
        if not rollover or writing is None:
            continue
        reasons: list[Msg] = []
        max_age = seconds(rollover.get("max_age"))
        age = age_days(writing.created_at_es, facts.now) or 0
        if max_age and age * 86400 > max(values["age_factor"] * max_age, 86400):
            reasons.append(
                T("it is {age} old (rollover at {max_age})", age=days(age), max_age=rollover["max_age"])
            )
        limit = rollover.get("max_primary_shard_size")
        per_shard = (writing.pri_store_bytes or 0) / (writing.primaries or 1)
        limit_bytes = _bytes(limit)
        if limit_bytes and per_shard > values["size_factor"] * limit_bytes:
            reasons.append(
                T("its primary shards hold {size} (rollover at {limit})", size=size(per_shard), limit=limit)
            )
        if not reasons:
            continue
        yield Finding(
            rule="lifecycle.rollover_stuck",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=WARNING,
            title=T("{pattern}: no rollover since {index}", pattern=family.name, index=writing.name),
            detail=T("The write index {index}: {reasons}.", index=writing.name, reasons=Join(", ", reasons)),
            evidence={"write_index": writing.name, "age_days": round(age, 1), "bytes_per_shard": per_shard},
            fix=request("GET", f"{writing.name}/_ilm/explain"),
            fix_note=T("Often a missing or wrong rollover alias (rollover indices), or a stopped ILM."),
        )


def _bytes(text: Any) -> float | None:
    units = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}
    value = str(text or "").strip().lower()
    for unit in ("tb", "gb", "mb", "kb", "b"):
        if value.endswith(unit) and value[: -len(unit)].replace(".", "", 1).isdigit():
            return float(value[: -len(unit)]) * units[unit]
    return None
