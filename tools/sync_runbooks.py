#!/usr/bin/env python3
"""sync_runbooks.py - scan the DBA team's runbooks repository and copy its runbooks into ES Manager.

Usage: make runbooks RUNBOOKS=../elasticsearch
       uv run --project backend python tools/sync_runbooks.py <repository> [--check]

It reads the repository with the same rules as Runbooks -> Import in the portal (a runbook is a Markdown
file that starts with a `topic:` header; the scripts, templates and settings files in its folder come with
it; a folder called archive/ does not), and replaces backend/esm/builtin_runbooks/ with exactly that, plus
SOURCE.json (repository, commit, commit date). Then it lists what is new, changed and removed since the
last copy.

  --check   only the list; exit code 1 when the copy is not up to date (for CI)

A new portal starts with the copy (esm migrate); an existing portal is offered what is new under
Runbooks -> Import -> "Runbooks that come with ES Manager".
"""

import argparse
import json
import posixpath
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from esm import runbooks
from esm.runbook_library import SOURCE_FILE

LIBRARY = Path(__file__).resolve().parents[1] / "backend" / "esm" / "builtin_runbooks"


def git(repo: Path, *args: str) -> str:
    try:
        out = subprocess.run(  # noqa: S603 - git, with our own arguments
            ["git", "-C", str(repo), *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return ""
    return out.stdout.strip()


def repository_files(repo: Path) -> dict[str, bytes]:
    """Every file of the repository by its path, without .git, dot-files and the folders the import skips."""
    out: dict[str, bytes] = {}
    for path in sorted(repo.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(repo).as_posix()
        parts = relative.split("/")
        if any(p in runbooks.SKIP_FOLDERS or p.startswith(".") for p in parts):
            continue
        out[relative] = path.read_bytes()
    return out


def library_files() -> dict[str, bytes]:
    if not LIBRARY.is_dir():
        return {}
    return {
        p.relative_to(LIBRARY).as_posix(): p.read_bytes()
        for p in sorted(LIBRARY.rglob("*"))
        if p.is_file() and p.name != SOURCE_FILE and "__pycache__" not in p.parts
    }


def clean_url(url: str) -> str:
    """The remote's address without a user or token."""
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        url = f"{scheme}://{rest.split('@', 1)[1]}"
    return url.removesuffix(".git")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repository", type=Path, help="a checkout of the runbooks repository")
    parser.add_argument("--check", action="store_true", help="only report; exit 1 if the copy is out of date")
    args = parser.parse_args()
    repo: Path = args.repository.resolve()
    if not repo.is_dir():
        parser.error(f"{repo} is not a folder")

    library = runbooks.read_library(repository_files(repo))
    if not library.runbooks:
        print(f"No runbook in {repo}: a runbook is a Markdown file that starts with a topic: header.")
        return 1
    chosen = {b.path for b in library.runbooks} | {p for b in library.runbooks for p in b.others}
    chosen |= {f.path for f in library.files}
    entries = repository_files(repo)
    wanted = {path: entries[path] for path in sorted(chosen)}
    current = library_files()
    titles = {b.path: b for b in library.runbooks}
    old_books = {b.path: b for b in runbooks.read_library(current).runbooks} if current else {}

    new = [p for p in wanted if p not in current]
    changed = [p for p in wanted if p in current and current[p] != wanted[p]]
    removed = [p for p in current if p not in wanted]

    commit = git(repo, "rev-parse", "HEAD")
    print(f"Repository: {repo}" + (f" (commit {commit[:12]})" if commit else " (not a git checkout)"))
    print(f"Runbooks: {len(library.runbooks)}, scripts and files: {len(library.files)}")

    def describe(path: str) -> str:
        book = titles.get(path) or old_books.get(path)
        other = runbooks.TRANSLATION.match(path)
        if book is None and other:
            return f"  {path}\n      the {other['lang']} version of {other['base']}.{other['ext']}"
        if book is None:
            return f"  {path}"
        changed_on = git(repo, "log", "-1", "--format=%cs", "--", path)
        when = f", last changed in git {changed_on}" if changed_on else ""
        return f"  {path}\n      {book.topic} / {book.platform} / {book.kind}: {book.title}{when}"

    for label, paths in (("New", new), ("Changed", changed), ("Removed", removed)):
        books = [p for p in paths if p.endswith((".md", ".markdown"))]
        files = [p for p in paths if p not in books]
        if books:
            print(f"\n{label} runbooks ({len(books)}):")
            print("\n".join(describe(p) for p in books))
        if files:
            print(f"\n{label} scripts and files ({len(files)}):")
            print("\n".join(f"  {p}" for p in files))
    if library.skipped:
        print(f"\nNot taken ({len(library.skipped)}), as the portal's import would skip them:")
        print("\n".join(f"  {p}: {why}" for p, why in library.skipped))

    out_of_date = bool(new or changed or removed)
    if not out_of_date:
        print("\nNo runbook or file changed since the last copy.")
    if args.check:
        return 1 if out_of_date else 0
    known = LIBRARY / SOURCE_FILE
    if not out_of_date and known.is_file() and json.loads(known.read_text("utf-8")).get("commit") == commit:
        return 0

    if LIBRARY.exists():
        shutil.rmtree(LIBRARY)
    for path, data in wanted.items():
        target = LIBRARY / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    source = {
        "repository": clean_url(git(repo, "remote", "get-url", "origin")) or repo.name,
        "commit": commit,
        "committed_at": git(repo, "log", "-1", "--format=%cI")
        or datetime.now(UTC).isoformat(timespec="seconds"),
        "synced_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (LIBRARY / SOURCE_FILE).write_text(json.dumps(source, indent=2) + "\n", "utf-8")
    print(f"\nCopied {len(wanted)} files to {LIBRARY.relative_to(LIBRARY.parents[2])}/, wrote {SOURCE_FILE}.")
    folders = sorted({posixpath.dirname(b.path) for b in library.runbooks})
    print("Runbook folders: " + ", ".join(folders))
    return 0


if __name__ == "__main__":
    sys.exit(main())
