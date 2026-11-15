"""Group indices into families: the index patterns people actually think in.

First rule that matches wins:
  1. data stream backing index         -> the data stream             (kind data_stream / system)
  2. rollover-style name "base-000042" -> the alias "base" if present (kind rollover)
  3. versioned name "base-v2"          -> the alias "base" if present (kind alias)
  4. a specific index template applies -> the template's pattern      (kind template)
  5. date suffix "base-2026.11.12"     -> "base-*"                    (kind dated)
  6. otherwise                         -> the index itself            (kind standalone)
Dot-prefixed and hidden indices land in kind "system".
"""

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase

ROLLOVER = re.compile(r"^(?P<base>.+)-\d{6}$")
VERSIONED = re.compile(r"^(?P<base>.+?)[-_]v\d+$")
# A real calendar-looking date at the end: 2026.11.12, 2026-11, 20261112, 2026.11.12.13, 2026_w45 ...
DATED = re.compile(r"^(?P<base>.+?)[-_.]?(?:(?:19|20)\d{2}(?:[-_.]?\d{2}){1,3}|(?:19|20)\d{2}[-_.]?w\d{2})$")
# Templates that match "everything" would collapse the catalog into one family.
MIN_LITERAL_PREFIX = 3


@dataclass(frozen=True)
class IndexRef:
    name: str
    uuid: str
    data_stream: str | None = None
    aliases: tuple[str, ...] = ()
    hidden: bool = False
    system: bool = False


@dataclass(frozen=True)
class TemplateRef:
    name: str
    patterns: tuple[str, ...]
    priority: int
    data_stream: bool = False
    legacy: bool = False


@dataclass(frozen=True)
class DataStreamRef:
    name: str
    template: str | None = None
    hidden: bool = False
    system: bool = False


@dataclass(frozen=True)
class Family:
    key: str
    name: str
    kind: str  # data_stream | rollover | alias | template | dated | standalone | system
    pattern: str
    template: str | None = None


def _literal_prefix(pattern: str) -> str:
    return pattern.split("*", 1)[0]


def governing_template(name: str, templates: list[TemplateRef]) -> tuple[TemplateRef, str] | None:
    """The template Elasticsearch would apply (composable first, highest priority), if it is specific."""
    for legacy in (False, True):
        candidates = sorted((t for t in templates if t.legacy == legacy), key=lambda t: -t.priority)
        for template in candidates:
            for pattern in template.patterns:
                if fnmatchcase(name, pattern):
                    if len(_literal_prefix(pattern)) < MIN_LITERAL_PREFIX or template.data_stream:
                        return None  # too broad to be a family, or meant for data streams
                    return template, pattern
    return None


def derive(
    indices: list[IndexRef], templates: list[TemplateRef], data_streams: list[DataStreamRef]
) -> dict[str, Family]:
    """uuid -> family, for every index of one cluster."""
    streams = {ds.name: ds for ds in data_streams}
    result: dict[str, Family] = {}
    for index in indices:
        result[index.uuid] = _family(index, templates, streams)
    return result


def _family(index: IndexRef, templates: list[TemplateRef], streams: dict[str, DataStreamRef]) -> Family:
    if index.data_stream:
        ds = streams.get(index.data_stream)
        system = index.data_stream.startswith(".") or bool(ds and (ds.hidden or ds.system))
        return Family(
            key=f"ds:{index.data_stream}",
            name=index.data_stream,
            kind="system" if system else "data_stream",
            pattern=index.data_stream,
            template=ds.template if ds else None,
        )

    if index.name.startswith(".") or index.system or index.hidden:
        base = _strip_suffix(index.name)
        return Family(
            key=f"sys:{base}", name=base, kind="system", pattern=f"{base}*" if base != index.name else base
        )

    rollover = ROLLOVER.match(index.name)
    if rollover:
        base = rollover["base"]
        alias = base if base in index.aliases else (index.aliases[0] if index.aliases else None)
        name = alias or f"{base}-*"
        return Family(key=f"rollover:{name}", name=name, kind="rollover", pattern=f"{base}-*")

    versioned = VERSIONED.match(index.name)
    if versioned and versioned["base"] in index.aliases:
        base = versioned["base"]
        return Family(key=f"alias:{base}", name=base, kind="alias", pattern=f"{base}*")

    governing = governing_template(index.name, templates)
    if governing:
        template, pattern = governing
        return Family(
            key=f"tpl:{template.name}:{pattern}",
            name=pattern,
            kind="template",
            pattern=pattern,
            template=template.name,
        )

    dated = DATED.match(index.name)
    if dated:
        base = dated["base"].rstrip("-_.")
        return Family(key=f"dated:{base}", name=f"{base}-*", kind="dated", pattern=f"{base}*")

    return Family(key=f"idx:{index.name}", name=index.name, kind="standalone", pattern=index.name)


def _strip_suffix(name: str) -> str:
    for regex in (ROLLOVER, DATED):
        match = regex.match(name)
        if match:
            return match["base"].rstrip("-_.")
    return name
