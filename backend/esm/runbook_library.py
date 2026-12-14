"""The runbooks that come with ES Manager: a copy of the DBA team's git repository (the runbooks, and the
scripts, templates and settings files in their folders), taken by `tools/sync_runbooks.py` before a build.

The copy lives in `esm/builtin_runbooks/` with the same paths as in git, and `SOURCE.json` says where it comes
from (repository, commit, commit date). A new portal starts with it (`esm migrate`); a portal that already has
runbooks is offered what changed under Runbooks -> Import, as with a .zip.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable

from esm import runbooks

SOURCE_FILE = "SOURCE.json"


@dataclass(frozen=True)
class Source:
    repository: str
    commit: str
    committed_at: str  # ISO 8601, the commit's date
    synced_at: str  # when the copy was taken


def root() -> Traversable:
    return files("esm") / "builtin_runbooks"


def _walk(node: Traversable, prefix: str) -> Iterator[tuple[str, Traversable]]:
    for child in sorted(node.iterdir(), key=lambda c: c.name):
        path = f"{prefix}{child.name}"
        if child.name.startswith(".") or child.name == "__pycache__":
            continue
        if child.is_dir():
            yield from _walk(child, f"{path}/")
        else:
            yield path, child


def entries() -> dict[str, bytes]:
    """The files of the copy, by their path in git (without SOURCE.json)."""
    base = root()
    if not base.is_dir():
        return {}
    return {path: item.read_bytes() for path, item in _walk(base, "") if path != SOURCE_FILE}


def source() -> Source | None:
    """Where the copy comes from, or None when this ES Manager carries no runbooks."""
    found = root() / SOURCE_FILE
    if not found.is_file():
        return None
    data = json.loads(found.read_text("utf-8"))
    return Source(
        repository=str(data.get("repository", "")),
        commit=str(data.get("commit", "")),
        committed_at=str(data.get("committed_at", "")),
        synced_at=str(data.get("synced_at", "")),
    )


def library() -> runbooks.Library:
    """The copy, read with the same rules as an imported .zip."""
    return runbooks.read_library(entries())
