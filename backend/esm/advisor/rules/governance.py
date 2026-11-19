"""Ownership and commitments: data nobody owns, projects above what they declared, and version drift."""

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, FleetFacts, user_family
from esm.advisor.rule import INFO, WARNING, Finding, rule
from esm.advisor.rules.common import GB, listing, size
from esm.i18n import N_, Join, T
from esm.onboarding.sizing import size as declared_size


@rule(
    "governance.unowned",
    "governance",
    N_("Data without an owner"),
    N_(
        "Index patterns that belong to no project have nobody to ask before deleting them, nobody to warn "
        "when "
        "they grow, and no one to bill."
    ),
    min_bytes=1_000_000,
)
def unowned(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    orphans = [
        f
        for f in facts.families
        if user_family(f) and f.project_id is None and f.store_bytes >= values["min_bytes"]
    ]
    if not orphans:
        return
    orphans.sort(key=lambda f: f.store_bytes, reverse=True)
    total = sum(f.store_bytes for f in orphans)
    yield Finding(
        rule="governance.unowned",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=INFO,
        title=T(
            "{cluster}: {count} index pattern(s) without an owner ({size})",
            cluster=facts.cluster.name,
            count=len(orphans),
            size=size(total),
        ),
        detail=T(
            "{patterns}. Projects → Unowned suggests likely owners.",
            patterns=listing([f"{f.name} ({size(f.store_bytes)})" for f in orphans]),
        ),
        evidence={"patterns": [f.key for f in orphans], "bytes": total},
    )


@rule(
    "governance.over_declared",
    "governance",
    N_("Bigger than declared"),
    N_(
        "The team's onboarding request declared a volume, and the cluster was chosen for it. Much more data "
        "than "
        "declared can fill the cluster for everyone."
    ),
    ratio=1.2,
    min_gb=1.0,
)
def over_declared(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    hot_nodes = max(len(facts.data_nodes), 1)
    for commitment in facts.commitments:
        family = facts.family(commitment.family_key)
        if family is None:
            continue
        sizing = declared_size(commitment.dataset, family.index_mode or "standard", 1, hot_nodes)
        declared = sizing.primary_gb * GB
        actual = family.pri_store_bytes
        if actual < values["min_gb"] * GB or actual <= values["ratio"] * declared:
            continue
        yield Finding(
            rule="governance.over_declared",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=family.key,
            family_key=family.key,
            project_id=family.project_id or commitment.project_id,
            severity=WARNING,
            title=T(
                "{pattern}: {actual} stored, {declared} declared",
                pattern=family.name,
                actual=size(actual),
                declared=size(declared),
            ),
            detail=T(
                "Request {request} (dataset {dataset}) declared about {declared} of primary data; the "
                "pattern holds "
                "{times:.1f} times that. Ask the team, then update the request or the cluster's capacity.",
                request=commitment.request,
                dataset=commitment.dataset.name,
                declared=size(declared),
                times=actual / declared,
            ),
            evidence={"declared_bytes": declared, "actual_bytes": actual, "request": commitment.request},
        )


@rule(
    "version.drift",
    "governance",
    N_("Different versions in one environment"),
    N_(
        "Clusters of one environment on different versions behave differently: what works in one may fail in "
        "another. Keep each environment on one version."
    ),
    fleet=True,
)
def drift(facts: FleetFacts, values: dict[str, Any]) -> Iterator[Finding]:
    by_environment: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for cluster in facts.clusters:
        if not cluster.version:
            continue
        minor = ".".join(cluster.version.split(".")[:2])
        by_environment[cluster.environment.slug][minor].append(cluster.name)
    for environment, versions in by_environment.items():
        if len(versions) < 2:
            continue
        yield Finding(
            rule="version.drift",
            cluster_id=None,
            object_kind="environment",
            object_key=environment,
            severity=INFO,
            title=T(
                "{environment}: clusters on {count} versions", environment=environment, count=len(versions)
            ),
            detail=T(
                "{versions}.",
                versions=Join(
                    "; ",
                    [
                        T("{version}: {clusters}", version=v, clusters=listing(sorted(n), 4))
                        for v, n in sorted(versions.items())
                    ],
                ),
            ),
            evidence={"versions": {v: sorted(n) for v, n in versions.items()}},
        )
