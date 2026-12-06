"""The DBA team's runbooks and scripts (admins only): imported from a .zip of their git repository, grouped by
topic with an option per platform, and the values of the runbooks' variables, kept per portal."""

import base64
import binascii
import posixpath
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import runbooks
from esm.api.deps import AdminUser, DbSession, client_ip
from esm.db.models import Runbook, RunbookFile, RunbookRevision, RunbookValue
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/runbooks", tags=["runbooks"])


class RunbookSummary(BaseModel):
    slug: str
    path: str
    title: str
    topic: str
    platform: str
    kind: str
    order: int | None
    version: int
    imported_at: datetime | None
    imported_by: str | None


class RunbookFileSummary(BaseModel):
    id: int
    path: str
    kind: str
    language: str
    version: int
    imported_at: datetime | None
    summary: str = ""  # what a script says it does, in one line


class Library(BaseModel):
    runbooks: list[RunbookSummary]
    files: list[RunbookFileSummary]
    uses: dict[str, list[int]]  # runbook slug -> the ids of the files it links to or names, in its order


class RunbookOut(RunbookSummary):
    body: str
    links: dict[str, str]  # relative link in the body -> its page in the portal
    variables: list[str]  # the variables its commands set or use
    files: list[RunbookFileSummary]  # the files it links to


class ScriptArgument(BaseModel):
    name: str
    example: str


class RunbookFileOut(RunbookFileSummary):
    content: str
    folder: str  # the folder of its runbooks: commands run from there
    relative: str  # its path from that folder ("scripts/push-images.sh")
    doc: str
    usage: str
    arguments: list[ScriptArgument]
    environment: list[str]  # variables the script requires
    variables: list[str]  # the variables it uses (templates: the ones filled in)
    used_by: list[RunbookSummary]


class VariableOut(BaseModel):
    name: str
    example: str
    comment: str
    group: str
    computed: bool
    secret: bool
    array: bool  # a bash array: the value is its words, space-separated
    value: str | None
    updated_at: datetime | None
    updated_by: str | None


class VariablesIn(BaseModel):
    values: dict[str, str | None] = Field(max_length=500)  # an empty value or null clears it


class RunbookVersion(BaseModel):
    version: int
    title: str | None
    saved_at: datetime
    saved_by: str | None


class RunbookVersionDetail(RunbookVersion):
    content: str


class ImportIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    data: str  # base64 of the .zip
    dry_run: bool = True  # show what would change; false applies it


class ImportChange(BaseModel):
    path: str
    title: str | None = None
    topic: str | None = None
    platform: str | None = None
    kind: str
    change: str  # new | changed | unchanged | removed


class ImportSkipped(BaseModel):
    path: str
    reason: str


class ImportOut(BaseModel):
    applied: bool
    runbooks: list[ImportChange]
    files: list[ImportChange]
    skipped: list[ImportSkipped]


def _sort_key(r: Runbook) -> tuple[int, str, str]:
    return (r.order if r.order is not None else 10_000, r.topic.lower(), r.platform)


async def _active_runbooks(db: AsyncSession) -> list[Runbook]:
    return sorted(await db.scalars(select(Runbook).where(Runbook.removed.is_(False))), key=_sort_key)


async def _active_files(db: AsyncSession) -> list[RunbookFile]:
    return list(
        await db.scalars(select(RunbookFile).where(RunbookFile.removed.is_(False)).order_by(RunbookFile.path))
    )


def _file_summary(f: RunbookFile) -> RunbookFileSummary:
    out = RunbookFileSummary.model_validate(f, from_attributes=True)
    if f.kind == "script":
        out.summary = runbooks.summary_line(runbooks.script_info(f.path, f.language, f.content).doc)
    return out


def _summary(r: Runbook) -> RunbookSummary:
    return RunbookSummary.model_validate(r, from_attributes=True)


def _targets(books: list[Runbook], files: list[RunbookFile]) -> dict[str, str]:
    targets = {r.path: f"/runbooks/{r.slug}" for r in books}
    targets.update({f.path: f"/runbooks/files/{f.id}" for f in files})
    return targets


def _catalog(books: list[Runbook], files: list[RunbookFile]) -> list[runbooks.Variable]:
    env = [(posixpath.basename(f.path), f.content) for f in files if f.kind == "env"]
    return runbooks.catalog(env, [(r.title, r.body) for r in books])


def _folder_of(path: str, books: list[Runbook]) -> str:
    """The deepest folder of a runbook that holds this file: the runbooks' commands run from there."""
    folders = sorted({posixpath.dirname(r.path) for r in books}, key=len, reverse=True)
    for folder in folders:
        if folder == "" or path.startswith(f"{folder}/"):
            return folder
    return posixpath.dirname(path)


@router.get("")
async def library(db: DbSession, admin: AdminUser) -> Library:
    """Every runbook and file in the portal (the removed ones stay in the database, not here)."""
    books, files = await _active_runbooks(db), await _active_files(db)
    ids = {f.path: f.id for f in files}
    return Library(
        runbooks=[_summary(r) for r in books],
        files=[_file_summary(f) for f in files],
        uses={r.slug: [ids[p] for p in runbooks.files_of(r.body, r.path, list(ids))] for r in books},
    )


@router.get("/variables")
async def variables(db: DbSession, admin: AdminUser) -> list[VariableOut]:
    """The runbooks' variables, with the value filled in for this portal's environment."""
    books, files = await _active_runbooks(db), await _active_files(db)
    saved = {v.name: v for v in await db.scalars(select(RunbookValue))}
    out: list[VariableOut] = []
    for variable in _catalog(books, files):
        kept = None if variable.secret or variable.computed else saved.get(variable.name)
        out.append(
            VariableOut(
                name=variable.name,
                example=variable.example,
                comment=variable.comment,
                group=variable.group,
                computed=variable.computed,
                secret=variable.secret,
                array=variable.array,
                value=kept.value if kept else None,
                updated_at=kept.updated_at if kept else None,
                updated_by=kept.updated_by if kept else None,
            )
        )
    return out


@router.put("/variables")
async def save_variables(
    body: VariablesIn, request: Request, db: DbSession, admin: AdminUser
) -> list[VariableOut]:
    """Keep the values of this environment; passwords and worked-out values are refused, never kept."""
    books, files = await _active_runbooks(db), await _active_files(db)
    known = {v.name: v for v in _catalog(books, files)}
    now = datetime.now(UTC)
    changed: list[str] = []
    for name, value in body.values.items():
        variable = known.get(name)
        if variable is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("No runbook uses the variable {name}", name=name)
            )
        if variable.secret:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                t("{name} is a password or key: the portal never keeps it", name=name),
            )
        if variable.computed:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("{name} is worked out on the server, not filled in", name=name)
            )
        value = (value or "").strip()
        if len(value) > 1000 or "\n" in value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("{name}: one line, up to 1000 characters", name=name)
            )
        existing = await db.get(RunbookValue, name)
        if not value:
            if existing is not None:
                await db.delete(existing)
                changed.append(name)
            continue
        if existing is None:
            db.add(RunbookValue(name=name, value=value, updated_at=now, updated_by=admin.username))
            changed.append(name)
        elif existing.value != value:
            existing.value, existing.updated_at, existing.updated_by = value, now, admin.username
            changed.append(name)
    if changed:
        record(
            db,
            "runbook.values",
            user=admin,
            target_type="runbook",
            details={"variables": changed},
            ip=client_ip(request),
        )
    await db.commit()
    return await variables(db, admin)


@router.post("/import")
async def import_library(body: ImportIn, request: Request, db: DbSession, admin: AdminUser) -> ImportOut:
    """A .zip of the repository (or of one folder of it): with `dry_run`, what would change; without, it is
    applied. Runbooks and files that left the repository are kept as removed, with their versions."""
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, t("{file}: could not be read", file=body.name)
        ) from exc
    try:
        parsed = runbooks.read_library(runbooks.unpack(data))
    except runbooks.ImportError_ as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if not parsed.runbooks:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            t(
                "No runbook in {file}: a runbook is a Markdown file that starts with a topic: header",
                file=body.name,
            ),
        )

    existing_books = {r.path: r for r in await db.scalars(select(Runbook))}
    existing_files = {f.path: f for f in await db.scalars(select(RunbookFile))}
    book_changes: list[ImportChange] = []
    file_changes: list[ImportChange] = []
    for book in parsed.runbooks:
        old = existing_books.get(book.path)
        if old is None or old.removed:
            change = "new"
        elif (old.sha256, old.title, old.topic, old.platform, old.kind, old.order) != (
            book.sha256,
            book.title,
            book.topic,
            book.platform,
            book.kind,
            book.order,
        ):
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
    out = ImportOut(
        applied=False,
        runbooks=book_changes,
        files=file_changes,
        skipped=[ImportSkipped(path=p, reason=r) for p, r in parsed.skipped],
    )
    if body.dry_run:
        return out

    now = datetime.now(UTC)
    taken = {r.slug for r in existing_books.values()}
    slugs = runbooks.unique_slugs([b.path for b in parsed.runbooks if b.path not in existing_books], taken)
    for book in parsed.runbooks:
        old = existing_books.get(book.path)
        if (
            old is not None
            and not old.removed
            and old.sha256 == book.sha256
            and (old.title, old.topic, old.platform, old.kind, old.order)
            == (book.title, book.topic, book.platform, book.kind, book.order)
        ):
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
        old.version = (old.version or 0) + 1
        old.imported_at, old.imported_by = now, admin.username
        await db.flush()
        db.add(
            RunbookRevision(
                runbook_id=old.id,
                version=old.version,
                title=old.title,
                content=old.body,
                saved_by=admin.username,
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
        old_file.imported_at, old_file.imported_by = now, admin.username
        await db.flush()
        db.add(
            RunbookRevision(
                file_id=old_file.id,
                version=old_file.version,
                content=old_file.content,
                saved_by=admin.username,
            )
        )
    for path, old in existing_books.items():
        if path not in paths:
            old.removed = True
    for path, old_file in existing_files.items():
        if path not in file_paths:
            old_file.removed = True
    counts = {
        kind: sum(1 for c in book_changes + file_changes if c.change == kind)
        for kind in ("new", "changed", "removed")
    }
    record(
        db,
        "runbook.import",
        user=admin,
        target_type="runbook",
        details={"file": body.name, **counts},
        ip=client_ip(request),
    )
    await db.commit()
    out.applied = True
    return out


async def _file(db: AsyncSession, file_id: int) -> RunbookFile:
    found = await db.get(RunbookFile, file_id)
    if found is None or found.removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("File not found"))
    return found


@router.get("/files/{file_id}")
async def get_file(file_id: int, db: DbSession, admin: AdminUser) -> RunbookFileOut:
    """A script, template or settings file: its text, what it says about itself, and the runbooks that link
    to it or name it."""
    found = await _file(db, file_id)
    books, files = await _active_runbooks(db), await _active_files(db)
    known = {v.name for v in _catalog(books, files)}
    used_by = [_summary(r) for r in books if found.path in runbooks.files_of(r.body, r.path, [found.path])]
    info = (
        runbooks.script_info(found.path, found.language, found.content)
        if found.kind == "script"
        else runbooks.ScriptInfo("", "", [], [])
    )
    folder = _folder_of(found.path, books)
    out = RunbookFileOut(
        **_file_summary(found).model_dump(),
        content=found.content,
        folder=folder,
        relative=found.path[len(folder) + 1 :] if folder else found.path,
        doc=info.doc,
        usage=info.usage,
        arguments=[ScriptArgument(name=a.name, example=a.example) for a in info.arguments],
        environment=info.environment,
        variables=runbooks.names_used(found.content, known | set(info.environment)),
        used_by=used_by,
    )
    return out


@router.get("/files/{file_id}/versions")
async def file_versions(file_id: int, db: DbSession, admin: AdminUser) -> list[RunbookVersion]:
    found = await _file(db, file_id)
    rows = await db.scalars(
        select(RunbookRevision)
        .where(RunbookRevision.file_id == found.id)
        .order_by(RunbookRevision.version.desc())
    )
    return [RunbookVersion.model_validate(r, from_attributes=True) for r in rows]


@router.get("/files/{file_id}/versions/{version}")
async def file_version(file_id: int, version: int, db: DbSession, admin: AdminUser) -> RunbookVersionDetail:
    found = await _file(db, file_id)
    row = await db.scalar(
        select(RunbookRevision).where(RunbookRevision.file_id == found.id, RunbookRevision.version == version)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such version"))
    return RunbookVersionDetail.model_validate(row, from_attributes=True)


async def _runbook(db: AsyncSession, slug: str) -> Runbook:
    found = await db.scalar(select(Runbook).where(Runbook.slug == slug))
    if found is None or found.removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Runbook not found"))
    return found


@router.get("/{slug}")
async def get_runbook(slug: str, db: DbSession, admin: AdminUser) -> RunbookOut:
    found = await _runbook(db, slug)
    books, files = await _active_runbooks(db), await _active_files(db)
    targets = _targets(books, files)
    resolved = runbooks.links(found.body, found.path, targets)
    by_path = {f.path: f for f in files}
    used = runbooks.files_of(found.body, found.path, list(by_path))
    known = {v.name for v in _catalog(books, files)}
    return RunbookOut(
        **_summary(found).model_dump(),
        body=found.body,
        links=resolved,
        variables=runbooks.names_used("\n".join(runbooks.code_blocks(found.body)), known),
        files=[_file_summary(by_path[p]) for p in used],
    )


@router.get("/{slug}/versions")
async def runbook_versions(slug: str, db: DbSession, admin: AdminUser) -> list[RunbookVersion]:
    found = await _runbook(db, slug)
    rows = await db.scalars(
        select(RunbookRevision)
        .where(RunbookRevision.runbook_id == found.id)
        .order_by(RunbookRevision.version.desc())
    )
    return [RunbookVersion.model_validate(r, from_attributes=True) for r in rows]


@router.get("/{slug}/versions/{version}")
async def runbook_version(slug: str, version: int, db: DbSession, admin: AdminUser) -> RunbookVersionDetail:
    found = await _runbook(db, slug)
    row = await db.scalar(
        select(RunbookRevision).where(
            RunbookRevision.runbook_id == found.id, RunbookRevision.version == version
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such version"))
    return RunbookVersionDetail.model_validate(row, from_attributes=True)
