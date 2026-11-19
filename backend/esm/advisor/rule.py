"""What an advisor rule is, what it finds, and how admins tune it.

A rule is a plain function over what collection already stored (no Elasticsearch calls): it returns the
findings it sees now. The engine compares them with the stored findings: new ones open, gone ones resolve.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from esm.i18n import N_, Text

if TYPE_CHECKING:
    from esm.advisor.facts import ClusterFacts, FleetFacts

INFO, WARNING, CRITICAL = "info", "warning", "critical"
SEVERITIES = (INFO, WARNING, CRITICAL)
SEVERITY_WORDS = (N_("info"), N_("warning"), N_("critical"))  # as people read them
CATEGORIES = {
    "sharding": N_("Shards"),
    "lifecycle": N_("Lifecycle and retention"),
    "mappings": N_("Mappings"),
    "modes": N_("Index modes and structure"),
    "resilience": N_("Resilience"),
    "security": N_("Security"),
    "governance": N_("Ownership and commitments"),
}


@dataclass
class Finding:
    rule: str
    cluster_id: int | None
    object_kind: str  # cluster | node | index | family | user | api_key | role_mapping | object | project
    object_key: str  # unique for the rule within the cluster and kind
    # Messages (esm.i18n), shown in each reader's language.
    title: Text  # specific: "tiny-shards: 12 primary shards for 49 KB"
    detail: Text  # why it matters, in plain words
    severity: str
    family_key: str | None = None
    project_id: int | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    fix: Text | None = None  # Kibana Dev Tools requests to run by hand (the portal never runs them)
    fix_note: Text | None = None


Values = dict[str, Any]


@dataclass(frozen=True)
class Rule:
    key: str
    category: str
    title: str  # English, marked N_(): t(rule.title) shows it in the reader's language
    description: str
    defaults: Values  # thresholds and options an admin may change
    check: Callable[..., Iterable[Finding]]
    fleet: bool = (
        False  # looks at all clusters at once (check(fleet, values)) instead of one (check(cluster, values))
    )


RULES: dict[str, Rule] = {}


def rule(
    key: str, category: str, title: str, description: str, *, fleet: bool = False, **defaults: Any
) -> Callable[[Callable[..., Iterable[Finding]]], Callable[..., Iterable[Finding]]]:
    """Register a rule: @rule("shards.small", "sharding", "Too many shards", "Why...", small_gb=1)."""

    def register(check: Callable[..., Iterable[Finding]]) -> Callable[..., Iterable[Finding]]:
        if key in RULES:
            raise ValueError(f"rule {key} registered twice")
        RULES[key] = Rule(key, category, title, description, dict(defaults), check, fleet)
        return check

    return register


@dataclass
class RuleConfig:
    """An admin's choices for one rule: on or off, off in some environments, and its values."""

    enabled: bool = True
    off_in: list[str] = field(default_factory=list)  # environment slugs where it does not run
    values: Values = field(default_factory=dict)

    def applies(self, environment: str | None) -> bool:
        return self.enabled and (environment is None or environment not in self.off_in)


def configs(raw: dict[str, Any] | None) -> dict[str, RuleConfig]:
    """The stored advisor setting ({"rules": {key: {...}}}) -> a config per known rule."""
    stored = (raw or {}).get("rules") or {}
    out: dict[str, RuleConfig] = {}
    for key, spec in RULES.items():
        given = stored.get(key) or {}
        values = {
            **spec.defaults,
            **{k: v for k, v in (given.get("values") or {}).items() if k in spec.defaults},
        }
        out[key] = RuleConfig(
            enabled=bool(given.get("enabled", True)), off_in=list(given.get("off_in") or []), values=values
        )
    return out


def run_cluster_rules(
    facts: "ClusterFacts", rule_configs: dict[str, RuleConfig]
) -> tuple[list[Finding], list[str]]:
    """Every per-cluster rule that applies to this cluster's environment. Returns findings and rule errors."""
    findings: list[Finding] = []
    errors: list[str] = []
    for key, spec in RULES.items():
        config = rule_configs.get(key) or RuleConfig(values=dict(spec.defaults))
        if spec.fleet or not config.applies(facts.environment):
            continue
        try:
            findings.extend(spec.check(facts, config.values))
        except Exception as exc:  # one broken rule must not hide the others
            errors.append(f"{key}: {exc}")
    return findings, errors


def run_fleet_rules(
    facts: "FleetFacts", rule_configs: dict[str, RuleConfig]
) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    errors: list[str] = []
    for key, spec in RULES.items():
        config = rule_configs.get(key) or RuleConfig(values=dict(spec.defaults))
        if not spec.fleet or not config.enabled:
            continue
        try:
            found = list(spec.check(facts, config.values))
        except Exception as exc:
            errors.append(f"{key}: {exc}")
            continue
        # A fleet rule's finding follows the switch of its cluster's (or its own) environment.
        for finding in found:
            environment = facts.environment_of(finding.cluster_id) or (
                finding.object_key if finding.object_kind == "environment" else None
            )
            if config.applies(environment):
                findings.append(finding)
    return findings, errors
