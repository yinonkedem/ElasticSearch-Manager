"""Security: keys that never expire, superusers, audit logs, and credentials nobody uses."""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts
from esm.advisor.rule import INFO, WARNING, Finding, rule
from esm.advisor.rules.common import age_days, days, listing, request
from esm.i18n import N_, Join, Msg, T

AUDIT_LICENSES = ("platinum", "enterprise", "trial")


@rule(
    "security.key_no_expiry",
    "security",
    N_("API keys that never expire"),
    N_(
        "A key without an expiry works forever, also after the application, or the person who made it, is "
        "gone. "
        "Give every key an expiration and rotate it."
    ),
)
def key_no_expiry(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for key in facts.objects.get("api_key", []):
        body = key.body or {}
        if body.get("expiration") or body.get("invalidated"):
            continue
        name = body.get("name") or key.name
        yield Finding(
            rule="security.key_no_expiry",
            cluster_id=facts.cluster.id,
            object_kind="api_key",
            object_key=key.name,
            severity=WARNING,
            title=T("API key {name} never expires", name=name),
            detail=Join(
                " ",
                [
                    T(
                        "Created by {user} for {metadata}.",
                        user=body.get("username") or "?",
                        metadata=str(body["metadata"]),
                    )
                    if body.get("metadata")
                    else T("Created by {user}.", user=body.get("username") or "?"),
                    T(
                        "Create a new key with an expiration, move the application to it, then invalidate "
                        "this one."
                    ),
                ],
            ),
            evidence={"id": key.name, "owner": body.get("username"), "metadata": body.get("metadata")},
            fix=request("DELETE", "_security/api_key", {"ids": [key.name]}),
            fix_note=T("Only once the application uses its new key."),
        )


@rule(
    "security.superuser",
    "security",
    N_("Superusers"),
    N_(
        "The superuser role may do anything, including reading every index and changing security. Give "
        "people and "
        "applications roles with only what they need."
    ),
    allowed=["elastic"],
)
def superusers(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    allowed = set(values.get("allowed") or [])
    for user in facts.objects.get("user", []):
        if user.builtin or user.name in allowed or "superuser" not in (user.body.get("roles") or []):
            continue
        if (user.body.get("metadata") or {}).get("_reserved"):
            continue
        last = facts.principals.get(f"user:{user.name}")
        yield Finding(
            rule="security.superuser",
            cluster_id=facts.cluster.id,
            object_kind="user",
            object_key=user.name,
            severity=WARNING,
            title=T("User {user} is a superuser", user=user.name),
            detail=(
                T(
                    "{name} has the superuser role; last seen in the audit log {date}. Give them a role for "
                    "their own "
                    "data instead.",
                    name=user.body.get("full_name") or user.name,
                    date=f"{last.last_seen_at:%Y-%m-%d}",
                )
                if last
                else T(
                    "{name} has the superuser role. Give them a role for their own data instead.",
                    name=user.body.get("full_name") or user.name,
                )
            ),
            evidence={"roles": user.body.get("roles")},
            fix=request("GET", f"_security/user/{user.name}"),
        )
    for mapping in facts.objects.get("role_mapping", []):
        if "superuser" in (mapping.body.get("roles") or []) and mapping.name not in allowed:
            yield Finding(
                rule="security.superuser",
                cluster_id=facts.cluster.id,
                object_kind="role_mapping",
                object_key=mapping.name,
                severity=WARNING,
                title=T("Role mapping {name} makes people superusers", name=mapping.name),
                detail=T("Everyone its rules match (for example an AD group) gets the superuser role."),
                evidence={"rules": mapping.body.get("rules")},
                fix=request("GET", f"_security/role_mapping/{mapping.name}"),
            )


@rule(
    "security.audit",
    "security",
    N_("Who did what not known"),
    N_(
        "With Platinum, Enterprise or a trial license, Elasticsearch can log every request. ES Manager "
        "reads that "
        "audit log to show who did what; without it, changes have no author."
    ),
    stale_hours=2,
)
def audit(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if (facts.cluster.license_type or "").lower() not in AUDIT_LICENSES:
        return
    if facts.audit_since is None:
        yield Finding(
            rule="security.audit",
            cluster_id=facts.cluster.id,
            object_kind="cluster",
            object_key=facts.cluster.slug,
            severity=INFO,
            title=T("{cluster}: no audit log read", cluster=facts.cluster.name),
            detail=T(
                "Turn on audit logging, ship it with Filebeat, and connect it in Admin → Audit logs "
                "(deploy/es-setup/README.md, section 7)."
            ),
        )
        return
    hours = ((facts.now - facts.audit_seen_at).total_seconds() / 3600) if facts.audit_seen_at else None
    if hours is not None and hours > values["stale_hours"]:
        yield Finding(
            rule="security.audit",
            cluster_id=facts.cluster.id,
            object_kind="cluster",
            object_key=facts.cluster.slug,
            severity=WARNING,
            title=T(
                "{cluster}: no audit events for {hours:.0f} hours", cluster=facts.cluster.name, hours=hours
            ),
            detail=T(
                "ES Manager reads the audit stream, but it has no new events of this cluster: check "
                "Filebeat on "
                "its nodes, and the audit settings."
            ),
            evidence={"last_seen": facts.audit_seen_at.isoformat() if facts.audit_seen_at else None},
        )


@rule(
    "security.unused",
    "security",
    N_("Accounts and keys not used"),
    N_(
        "Users and API keys nobody uses are risk without benefit: remove them, or ask their owners. ES "
        "Manager "
        "can tell only for the time its audit log covers."
    ),
    days=90,
)
def unused(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    covered = age_days(facts.audit_since, facts.now)
    if covered is None or covered < values["days"]:
        return  # the audit log does not go back far enough to say
    idle: list[tuple[str, Msg]] = []  # (English, for the order and the evidence), message
    for user in facts.objects.get("user", []):
        if user.builtin or (user.body.get("metadata") or {}).get("_reserved"):
            continue
        if f"user:{user.name}" not in facts.principals:
            idle.append((f"user {user.name}", T("user {name}", name=user.name)))
    for key in facts.objects.get("api_key", []):
        if f"apikey:{key.name}" not in facts.principals:
            name = (key.body or {}).get("name") or key.name
            idle.append((f"API key {name}", T("API key {name}", name=name)))
    idle.sort(key=lambda item: item[0])
    if not idle:
        return
    yield Finding(
        rule="security.unused",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=INFO,
        title=T(
            "{cluster}: {count} account(s) and key(s) unused for {time}",
            cluster=facts.cluster.name,
            count=len(idle),
            time=days(covered),
        ),
        detail=T(
            "Not in the audit log since it starts: {names}.",
            names=listing([message for _, message in idle], 8),
        ),
        evidence={"unused": [english for english, _ in idle]},
    )
