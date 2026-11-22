"""The naming rule of the cluster report: an index's system is its first word, its subsystem the second. The
same rule decides the owner of a whole system (an ownership rule of kind "system")."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from esm.reports.es_index_report import system_of
from esm.telemetry.config import load_setting, save_setting

SETTING = "index_report"  # {"separators": "-_", "patterns": ["aaa_legacy*"], "include_system": false}
DEFAULT_SEPARATORS = "-_"


@dataclass(frozen=True)
class Naming:
    separators: str = DEFAULT_SEPARATORS  # characters between the words of a name
    patterns: tuple[str, ...] = field(default_factory=tuple)  # forced patterns: first match wins
    include_system: bool = False  # internal indices (names starting with a dot) too

    def as_dict(self) -> dict[str, Any]:
        return {
            "separators": self.separators,
            "patterns": list(self.patterns),
            "include_system": self.include_system,
        }


def naming_of(raw: dict[str, Any] | None) -> Naming:
    raw = raw or {}
    return Naming(
        separators=str(raw.get("separators") or DEFAULT_SEPARATORS),
        patterns=tuple(str(p) for p in raw.get("patterns") or [] if p),
        include_system=bool(raw.get("include_system")),
    )


async def load_naming(db: AsyncSession) -> Naming:
    return naming_of(await load_setting(db, SETTING))


async def save_naming(db: AsyncSession, naming: Naming, by: str | None) -> None:
    await save_setting(db, SETTING, naming.as_dict(), by)


def family_systems(name: str, pattern: str, kind: str, naming: Naming) -> set[str]:
    """The systems an index pattern of the catalog belongs to (lower case): one, as a rule."""
    if kind == "data_stream":
        return {system_of(name, naming.separators, data_stream=name).lower()}
    return {system_of(n, naming.separators).lower() for n in (name, pattern) if n}
