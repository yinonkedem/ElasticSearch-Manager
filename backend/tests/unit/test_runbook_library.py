"""The runbooks that come with ES Manager: the copy reads like an imported .zip, says where it comes from, and
tools/sync_runbooks.py makes it from a repository with the portal's own rules."""

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

from esm import runbook_import, runbook_library, runbooks
from esm.runbook_import import ImportChange, ImportOut
from tests.unit.test_runbooks import DEPLOY, ENV, PUSH, UPGRADE

TOOL = Path(__file__).parents[3] / "tools" / "sync_runbooks.py"


def test_the_copy_reads_like_an_import() -> None:
    library = runbook_library.library()
    source = runbook_library.source()
    assert source is not None and source.repository and len(source.commit) == 40
    assert datetime.fromisoformat(source.committed_at) <= datetime.now(UTC)
    assert library.runbooks and not library.skipped  # the sync tool copies only what the import takes
    for book in library.runbooks:
        assert book.topic and book.title and book.platform in runbooks.PLATFORMS
    paths = {b.path for b in library.runbooks} | {p for b in library.runbooks for p in b.others}
    paths |= {f.path for f in library.files}
    assert all(book.translations.get("he") for book in library.runbooks)  # every runbook in Hebrew too
    assert set(runbook_library.entries()) == paths  # nothing else in the folder
    # every file belongs to the folder of a runbook
    folders = {b.path.rsplit("/", 1)[0] for b in library.runbooks}
    assert all(any(f.path.startswith(f"{folder}/") for folder in folders) for f in library.files)


def test_the_upgrade_runbooks_are_in_the_copy() -> None:
    books = {b.path: b for b in runbook_library.library().runbooks}
    scripts = {f.path for f in runbook_library.library().files}
    folder = "rhel-vms/upgrade-9.3.3-to-9.5.7"
    assert books[f"{folder}/01-upgrade-with-scripts.md"].topic == "Upgrade"
    assert books[f"{folder}/02-upgrade-manual.md"].platform == "vms"
    assert f"{folder}/scripts/upgrade-es-node.sh" in scripts and f"{folder}/scripts/env.example.sh" in scripts


def change(path: str, kind: str) -> ImportChange:
    return ImportChange(path=path, kind="script", change=kind)


def test_newer_counts_new_and_changed_older_than_the_copy() -> None:
    out = ImportOut(
        applied=False,
        runbooks=[],
        files=[
            change("a.sh", "new"),
            change("b.sh", "changed"),
            change("c.sh", "changed"),
            change("d.sh", "removed"),
        ],
        skipped=[],
    )
    committed = datetime(2026, 12, 14, tzinfo=UTC)
    portal = {"b.sh": datetime(2026, 12, 1, tzinfo=UTC), "c.sh": datetime(2026, 12, 20, tzinfo=UTC)}
    # a.sh is new, b.sh was imported before the copy's commit; c.sh came later (a newer .zip): not counted
    assert runbook_import.builtin_newer(out, portal, committed) == 2
    assert runbook_import.builtin_newer(out, portal, None) == 3


def load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_runbooks", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603, S607


def test_sync_tool_copies_what_the_import_takes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "elasticsearch"
    for path, text in {
        "kubernetes/eck/01-deploy.md": DEPLOY,
        "kubernetes/eck/scripts/push-images.sh": PUSH,
        "kubernetes/eck/scripts/env.example.sh": ENV,
        "kubernetes/eck/archive/old.sh": "echo old\n",
        "kubernetes/eck/scripts/.shellcheckrc": "disable=SC2015\n",
        "rhel-vms/03-upgrade.md": UPGRADE,
        "README.md": "# no header: stays in git\n",
    }.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    (repo / "rhel-vms" / "runbook.pdf").write_bytes(b"%PDF\x00\x01")
    git(repo, "init", "-q")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "runbooks")
    git(repo, "remote", "add", "origin", "https://user:token@github.example/team/elasticsearch.git")

    tool = load_tool()
    library = tmp_path / "library"
    monkeypatch.setattr(tool, "LIBRARY", library)
    monkeypatch.setattr(sys, "argv", ["sync_runbooks.py", str(repo), "--check"])
    assert tool.main() == 1  # nothing copied yet: out of date
    monkeypatch.setattr(sys, "argv", ["sync_runbooks.py", str(repo)])
    assert tool.main() == 0
    copied = sorted(p.relative_to(library).as_posix() for p in library.rglob("*") if p.is_file())
    assert copied == [
        "SOURCE.json",
        "kubernetes/eck/01-deploy.md",
        "kubernetes/eck/scripts/env.example.sh",
        "kubernetes/eck/scripts/push-images.sh",
        "rhel-vms/03-upgrade.md",
    ]
    source = json.loads((library / "SOURCE.json").read_text())
    assert source["repository"] == "https://github.example/team/elasticsearch"  # no token kept
    assert len(source["commit"]) == 40
    report = capsys.readouterr().out
    assert "New runbooks (2)" in report and "rhel-vms/runbook.pdf: " in report
    monkeypatch.setattr(sys, "argv", ["sync_runbooks.py", str(repo), "--check"])
    assert tool.main() == 0  # up to date now
