"""Mappings: field limits, type conflicts, fields added by themselves, unused fields, and what ES Manager set
up that someone changed outside the portal."""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_family
from esm.advisor.rule import CRITICAL, INFO, WARNING, Finding, rule
from esm.advisor.rules.common import age_days, commented, listing, request, requests
from esm.i18n import N_, Join, T, from_json

MANAGED_KINDS = (
    "index_template",
    "component_template",
    "ilm_policy",
    "ingest_pipeline",
    "role",
    "role_mapping",
)


@rule(
    "mapping.field_limit",
    "mappings",
    N_("Close to the field limit"),
    N_(
        "An index refuses documents with new fields once it has index.mapping.total_fields.limit fields "
        "(1,000 "
        "by default). Many fields also use heap and slow every search."
    ),
    warn_ratio=0.8,
    critical_ratio=0.95,
)
def field_limit(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for family in facts.families:
        if not user_family(family) or not family.max_field_count or not family.fields_limit:
            continue
        ratio = family.max_field_count / family.fields_limit
        if ratio < values["warn_ratio"]:
            continue
        yield Finding(
            rule="mapping.field_limit",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=CRITICAL if ratio >= values["critical_ratio"] else WARNING,
            title=T(
                "{pattern}: {fields:,} of {limit:,} fields ({ratio:.0%})",
                pattern=family.name,
                fields=family.max_field_count,
                limit=family.fields_limit,
                ratio=ratio,
            ),
            detail=T(
                "New fields are added by dynamic mapping until the limit, then documents are refused. Map "
                "only the "
                "fields you search (dynamic: false keeps the rest in _source), or store free-form keys in "
                "one "
                "flattened field."
            ),
            evidence={"fields": family.max_field_count, "limit": family.fields_limit},
            fix=requests(
                commented(
                    T("# Stop adding fields by themselves (new indices: put it in the template)"),
                    request("PUT", f"{family.newest_index or family.pattern}/_mapping", {"dynamic": "false"}),
                ),
                commented(
                    T("# Or, for now, raise the limit (it only moves the problem)"),
                    request(
                        "PUT",
                        f"{family.newest_index or family.pattern}/_settings",
                        {"index.mapping.total_fields.limit": int(family.fields_limit * 1.5)},
                    ),
                ),
            ),
        )


@rule(
    "mapping.type_conflict",
    "mappings",
    N_("A field with different types"),
    N_(
        "When one field is a number in some indices of a pattern and text in others, searches and "
        "aggregations "
        "across the pattern fail or skip data, and Kibana shows the field as a conflict."
    ),
)
def type_conflicts(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for family in facts.families:
        conflicts = family.type_conflicts or {}
        if not user_family(family) or not conflicts:
            continue
        fields = sorted(conflicts)
        first = fields[0]
        types = conflicts[first]
        described = Join(
            "; ",
            [
                T("{type} in {indices}", type=t, indices=listing(sorted(names), 3))
                for t, names in sorted(types.items())
            ],
        )
        yield Finding(
            rule="mapping.type_conflict",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=WARNING,
            title=(
                T(
                    "{pattern}: {fields} has more than one type",
                    pattern=family.name,
                    fields=listing(fields, 3),
                )
                if len(fields) == 1
                else T(
                    "{pattern}: {fields} have more than one type",
                    pattern=family.name,
                    fields=listing(fields, 3),
                )
            ),
            detail=T(
                "{field}: {types}. Map it explicitly in the template; old indices keep their type until "
                "they are "
                "reindexed or deleted.",
                field=first,
                types=described,
            ),
            evidence={"fields": {f: {t: sorted(n) for t, n in conflicts[f].items()} for f in fields}},
            fix=request(
                "GET",
                f"_index_template/{family.template}" if family.template else f"{family.pattern}/_mapping",
            ),
            fix_note=T("Add the field with one type to the index template's mappings."),
        )


@rule(
    "mapping.growth",
    "mappings",
    N_("Fields added by themselves"),
    N_(
        "Many new fields in a week usually means documents carry free-form keys (ids, dates, user input) as "
        "field names: the mapping grows until the field limit."
    ),
    fields_per_week=100,
)
def mapping_growth(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    added: dict[str, list[str]] = {}
    for change in facts.changes:
        if change.kind != "index.mapping_changed" or not change.family_key:
            continue
        for item in (change.details or {}).get("added") or []:
            if isinstance(item, dict) and item.get("path"):
                added.setdefault(change.family_key, []).append(str(item["path"]))
    for key, paths in added.items():
        unique = sorted(set(paths))
        family = facts.family(key)
        if len(unique) < values["fields_per_week"] or (family and not user_family(family)):
            continue
        yield Finding(
            rule="mapping.growth",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=key,
            family_key=key,
            project_id=family.project_id if family else None,
            severity=WARNING,
            title=T(
                "{pattern}: {count} new fields in a week",
                pattern=family.name if family else key,
                count=len(unique),
            ),
            detail=T(
                "Added: {fields}. Use a flattened field for free-form keys, or dynamic: false.",
                fields=listing(unique, 8),
            ),
            evidence={"added": len(unique), "examples": unique[:20]},
            fix=request(
                "PUT",
                f"{family.newest_index if family and family.newest_index else key}/_mapping",
                {"dynamic": "false"},
            ),
        )


@rule(
    "mapping.unused",
    "mappings",
    N_("Fields nobody searches"),
    N_(
        "Every indexed field takes disk and heap. Fields no search, aggregation or sort has used since the "
        "shards "
        "started can often be kept in _source only (index: false, doc_values: false)."
    ),
    min_fields=50,
    max_used_ratio=0.3,
    min_days=7,
)
def unused_fields(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for family in facts.families:
        usage = family.field_usage
        observed = age_days(family.field_usage_since, facts.now)
        if not user_family(family) or usage is None or (family.max_field_count or 0) < values["min_fields"]:
            continue
        if observed is None or observed < values["min_days"]:
            continue  # too little time to say a field is not used
        used = [f for f, counts in usage.items() if isinstance(counts, dict) and counts.get("any")]
        total = family.max_field_count or 0
        if len(used) / total > values["max_used_ratio"]:
            continue
        yield Finding(
            rule="mapping.unused",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id,
            severity=INFO,
            title=T(
                "{pattern}: {unused:,} of {total:,} fields not used in {days:.0f} days",
                pattern=family.name,
                unused=total - len(used),
                total=total,
                days=observed,
            ),
            detail=T(
                "See the index pattern's Fields tab for the list. Mapping them with index: false and "
                "doc_values: "
                "false (in the template) saves disk; they stay in _source."
            ),
            evidence={"fields": total, "used": len(used), "days": round(observed)},
        )


@rule(
    "objects.changed_outside",
    "governance",
    N_("Changed outside ES Manager"),
    N_(
        "ES Manager set these objects up for an approved request. A change made directly on the cluster is "
        "not "
        "in the request: the next setup may undo it, or it may break what the team was promised."
    ),
)
def changed_outside(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    managed = {
        (o.kind, o.name): o for kind in MANAGED_KINDS for o in facts.objects.get(kind, []) if o.managed_by_esm
    }
    slugs = {p.slug: p.id for p in facts.projects.values()}
    for change in facts.changes:
        kind, _, what = change.kind.partition(".")
        row = managed.get((kind, change.object_name))
        actor = change.actor or {}
        if what != "updated" or row is None:
            continue
        if actor.get("via") == "ES Manager" or actor.get("status") == "automatic":
            continue  # ES Manager's own setup, or Elasticsearch itself
        meta = row.body.get("_meta") or row.body.get("metadata") or {}
        requests_of = meta.get("request_id") or ", ".join(meta.get("request_ids") or [])
        who = actor.get("user") if actor.get("status") == "found" else None
        yield Finding(
            rule="objects.changed_outside",
            cluster_id=facts.cluster.id,
            object_kind="object",
            object_key=f"{kind}:{change.object_name}",
            project_id=slugs.get(str(meta.get("project") or "")),
            severity=WARNING,
            title=(
                T("{object}: changed outside ES Manager by {user}", object=change.object_name, user=who)
                if who
                else T("{object}: changed outside ES Manager", object=change.object_name)
            ),
            detail=Join(
                " ",
                [
                    T("{change}.", change=from_json(change.summary_msg) or change.summary),
                    T("ES Manager set it up for {requests}.", requests=requests_of) if requests_of else "",
                    T(
                        "Run that request's dry run to see the difference, or record the change in a new "
                        "request."
                    ),
                ],
            ),
            evidence={"change_id": change.id, "actor": actor or None},
        )
