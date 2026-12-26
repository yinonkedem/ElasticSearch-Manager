"""Bringing a library of runbooks into the portal: from a .zip of the git repository, or from the copy that
comes with ES Manager. First what would change (new, changed, removed, unchanged), then, when applied, a new
version of each runbook and file that changed. Nothing is deleted: what left the library is kept as
removed."""

from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from esm import runbook_library, runbooks
from esm.db.models import Runbook, RunbookFile, RunbookRevision, User
from esm.portal_audit import record

BUILTIN_NAME = "ES Manager"  # who imported what came with ES Manager
SEED_LOCK = 0x45534D5242  # pg_advisory_xact_lock key: one `esm migrate` at a time seeds the runbooks


class ImportChange(BaseModel):
    path: str
    title: str | None = None
    topic: str | None = None
    platform: str | None = None
    kind: str
    change: str  # new | changed | unchanged | removed
    languages: list[str] = []  # besides English, for a runbook


class ImportSkipped(BaseModel):
    path: str
    reason: str


class ImportOut(BaseModel):
    applied: bool
    runbooks: list[ImportChange]
    files: list[ImportChange]
    skipped: list[ImportSkipped]


def _same_book(old: Runbook, book: runbooks.ParsedRunbook) -> bool:
    return (old.sha256, old.title, old.topic, old.platform, old.kind, old.order) == (
        book.sha256,
        book.title,
        book.topic,
        book.platform,
        book.kind,
        book.order,
    )


async def changes(db: AsyncSession, parsed: runbooks.Library) -> ImportOut:
    """What applying the library would change in this portal."""
    existing_books = {r.path: r for r in await db.scalars(select(Runbook))}
    existing_files = {f.path: f for f in await db.scalars(select(RunbookFile))}
    book_changes: list[ImportChange] = []
    file_changes: list[ImportChange] = []
    for book in parsed.runbooks:
        old = existing_books.get(book.path)
        if old is None or old.removed:
            change = "new"
        elif not _same_book(old, book):
            change = "changed"
        else:
            change = "unchanged"
        book_changes.append(
            ImportChange(
                path=book.path,
                title=book.title,
                topic=book.topic,
                platform=book.platform,
                kind=book.kind,
                change=change,
                languages=sorted(book.translations),
            )
        )
    for file in parsed.files:
        old_file = existing_files.get(file.path)
        if old_file is None or old_file.removed:
            change = "new"
        elif (old_file.sha256, old_file.kind) != (file.sha256, file.kind):
            change = "changed"
        else:
            change = "unchanged"
        file_changes.append(ImportChange(path=file.path, kind=file.kind, change=change))
    paths = {b.path for b in parsed.runbooks}
    for path, old in existing_books.items():
        if path not in paths and not old.removed:
            book_changes.append(
                ImportChange(
                    path=path,
                    title=old.title,
                    topic=old.topic,
                    platform=old.platform,
                    kind=old.kind,
                    change="removed",
                )
            )
    file_paths = {f.path for f in parsed.files}
    for path, old_file in existing_files.items():
        if path not in file_paths and not old_file.removed:
            file_changes.append(ImportChange(path=path, kind=old_file.kind, change="removed"))
    return ImportOut(
        applied=False,
        runbooks=book_changes,
        files=file_changes,
        skipped=[ImportSkipped(path=p, reason=r) for p, r in parsed.skipped],
    )


async def apply(
    db: AsyncSession,
    parsed: runbooks.Library,
    *,
    name: str,
    source: str,
    user: User | None = None,
    username: str = BUILTIN_NAME,
    ip: str | None = None,
) -> ImportOut:
    """Apply the library (`source`: "zip" or "built-in"), record it in the portal's audit log, and commit."""
    out = await changes(db, parsed)
    who = user.username if user else username
    existing_books = {r.path: r for r in await db.scalars(select(Runbook))}
    existing_files = {f.path: f for f in await db.scalars(select(RunbookFile))}
    now = datetime.now(UTC)
    taken = {r.slug for r in existing_books.values()}
    slugs = runbooks.unique_slugs([b.path for b in parsed.runbooks if b.path not in existing_books], taken)
    for book in parsed.runbooks:
        old = existing_books.get(book.path)
        if old is not None and not old.removed and _same_book(old, book):
            continue
        if old is None:
            old = Runbook(path=book.path, slug=slugs[book.path], version=0)
            db.add(old)
        old.title, old.topic, old.platform, old.kind, old.order = (
            book.title,
            book.topic,
            book.platform,
            book.kind,
            book.order,
        )
        old.body, old.sha256, old.removed = book.body, book.sha256, False
        old.translations = book.translations
        old.version = (old.version or 0) + 1
        old.imported_at, old.imported_by = now, who
        await db.flush()
        db.add(
            RunbookRevision(
                runbook_id=old.id,
                version=old.version,
                title=old.title,
                content=old.body,
                translations=book.translations,
                saved_by=who,
            )
        )
    for file in parsed.files:
        old_file = existing_files.get(file.path)
        if (
            old_file is not None
            and not old_file.removed
            and (old_file.sha256, old_file.kind) == (file.sha256, file.kind)
        ):
            continue
        if old_file is None:
            old_file = RunbookFile(path=file.path, version=0)
            db.add(old_file)
        old_file.kind, old_file.language, old_file.content = file.kind, file.language, file.content
        old_file.sha256, old_file.removed = file.sha256, False
        old_file.version = (old_file.version or 0) + 1
        old_file.imported_at, old_file.imported_by = now, who
        await db.flush()
        db.add(
            RunbookRevision(
                file_id=old_file.id,
                version=old_file.version,
                content=old_file.content,
                saved_by=who,
            )
        )
    paths = {b.path for b in parsed.runbooks}
    file_paths = {f.path for f in parsed.files}
    for path, old in existing_books.items():
        if path not in paths:
            old.removed = True
    for path, old_file in existing_files.items():
        if path not in file_paths:
            old_file.removed = True
    counts = {
        kind: sum(1 for c in out.runbooks + out.files if c.change == kind)
        for kind in ("new", "changed", "removed")
    }
    details: dict[str, object] = {"file": name, "source": source, **counts}
    if source == "built-in" and (found := runbook_library.source()):
        details["commit"] = found.commit
    record(
        db,
        "runbook.import",
        user=user,
        username=None if user else username,
        target_type="runbook",
        details=details,
        ip=ip,
    )
    await db.commit()
    out.applied = True
    return out


def builtin_newer(out: ImportOut, portal: dict[str, datetime | None], committed_at: datetime | None) -> int:
    """How many runbooks and files the built-in copy would add or update: new ones, and changed ones whose
    copy in the portal was imported before the built-in copy's commit (a later .zip from git is newer, so it
    is not counted). `portal` maps a path to when the portal imported it."""
    count = 0
    for change in out.runbooks + out.files:
        if change.change == "new":
            count += 1
        elif change.change == "changed":
            imported = portal.get(change.path)
            if committed_at is None or imported is None or imported < committed_at:
                count += 1
    return count


async def seed_builtin(db: AsyncSession) -> ImportOut | None:
    """Put the runbooks that come with ES Manager into a portal that never had any. Several `esm migrate`
    may run at once (one per pod): a transaction lock lets one of them do it. None when nothing was done."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SEED_LOCK})
    if await db.scalar(select(func.count()).select_from(Runbook)):
        await db.commit()
        return None
    parsed = runbook_library.library()
    if not parsed.runbooks:
        await db.commit()
        return None
    return await apply(db, parsed, name=BUILTIN_NAME, source="built-in")
