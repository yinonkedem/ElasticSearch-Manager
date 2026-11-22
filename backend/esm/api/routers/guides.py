"""Guides for the teams and runbooks for the DBA team: everyone reads guides; admins read runbooks, write."""

import base64
import binascii
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import guides
from esm.api.deps import AdminUser, AnyUser, AppSettings, DbSession, client_ip
from esm.auth.rbac import ADMIN
from esm.db.models import Guide, GuideFile, GuideImage, GuideRevision, User
from esm.db.models.guides import EVERYONE
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/guides", tags=["guides"])

Audience = Literal["everyone", "team"]


class GuideSummary(BaseModel):
    id: int
    slug: str
    title: str
    summary: str | None
    audience: str
    category: str | None
    tags: list[str]
    version: int
    updated_at: datetime | None
    updated_by: str | None


class GuideFileOut(BaseModel):
    id: int
    filename: str
    size: int
    created_at: datetime
    created_by: str | None


class GuideOut(GuideSummary):
    body: str
    files: list[GuideFileOut] = Field(default_factory=list)  # the Word file it was made from, to download


class GuideIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=500)
    body: str = Field(default="", max_length=guides.MAX_TEXT)
    audience: Audience = "everyone"
    category: str | None = Field(default=None, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=20)
    version: int | None = (
        None  # the version this edit started from: someone else's save in between is refused
    )


class GuideVersion(BaseModel):
    version: int
    title: str
    saved_at: datetime
    saved_by: str | None


class GuideVersionDetail(GuideVersion):
    summary: str | None
    body: str
    audience: str
    category: str | None
    tags: list[str]


class GuideImageIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    data: str = Field(min_length=1, max_length=4 * guides.MAX_IMAGE)  # base64


class GuideImageOut(BaseModel):
    id: int
    url: str
    markdown: str


class GuideUpload(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    data: str  # base64


class GuideImportIn(BaseModel):
    files: list[GuideUpload] = Field(min_length=1, max_length=50)
    audience: Audience = "team"  # files without a manifest: runbooks unless chosen otherwise
    category: str | None = Field(default=None, max_length=80)
    replace: bool = False  # a guide whose short name exists is updated (a new version) instead of added


class GuideImported(BaseModel):
    slug: str
    title: str
    source: str
    updated: bool
    missing_images: list[str]


class GuideImportOut(BaseModel):
    guides: list[GuideImported]
    skipped: list[str]


def _is_admin(user: User) -> bool:
    return ADMIN in (user.roles or [])


def _summary(guide: Guide) -> GuideSummary:
    return GuideSummary.model_validate(guide, from_attributes=True)


async def _guide_out(db: AsyncSession, guide: Guide) -> GuideOut:
    rows = (
        await db.execute(
            select(
                GuideFile.id, GuideFile.filename, GuideFile.size, GuideFile.created_at, GuideFile.created_by
            )
            .where(GuideFile.guide_id == guide.id)
            .order_by(GuideFile.created_at)
        )
    ).all()
    out = GuideOut.model_validate(guide, from_attributes=True)
    out.files = [GuideFileOut.model_validate(row, from_attributes=True) for row in rows]
    return out


def _clean_tags(tags: list[str]) -> list[str]:
    return list(dict.fromkeys(tag.strip().lower()[:40] for tag in tags if tag.strip()))


async def _visible(db: AsyncSession, user: User, slug: str) -> Guide:
    guide = await db.scalar(select(Guide).where(Guide.slug == slug))
    if guide is None or (guide.audience != EVERYONE and not _is_admin(user)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Guide not found"))
    return guide


async def _unique_slug(db: AsyncSession, base: str, keep: int | None = None) -> str:
    slug, n = base, 1
    while True:
        found = await db.scalar(select(Guide.id).where(Guide.slug == slug))
        if found is None or found == keep:
            return slug
        n += 1
        slug = f"{base[:110]}-{n}"


def _revision(guide: Guide, by: str | None) -> GuideRevision:
    return GuideRevision(
        guide_id=guide.id,
        version=guide.version,
        title=guide.title,
        summary=guide.summary,
        body=guide.body,
        audience=guide.audience,
        category=guide.category,
        tags=list(guide.tags or []),
        saved_by=by,
    )


async def _attach_images(db: AsyncSession, guide: Guide) -> None:
    """Pictures uploaded while the guide was new (not saved yet) belong to it once its body shows them."""
    ids = guides.image_ids(guide.body)
    if ids:
        for image in await db.scalars(
            select(GuideImage).where(GuideImage.id.in_(ids), GuideImage.guide_id.is_(None))
        ):
            image.guide_id = guide.id


@router.get("")
async def list_guides(
    db: DbSession,
    user: AnyUser,
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None, max_length=80),
    tag: str | None = Query(default=None, max_length=40),
) -> list[GuideSummary]:
    """The guides this person may read: everyone's, and the team's runbooks for admins."""
    query = select(Guide).order_by(Guide.category.nulls_last(), Guide.title)
    if not _is_admin(user):
        query = query.where(Guide.audience == EVERYONE)
    if category:
        query = query.where(Guide.category == category)
    if tag:
        query = query.where(Guide.tags.contains([tag.strip().lower()]))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Guide.title.ilike(like), Guide.summary.ilike(like), Guide.body.ilike(like)))
    return [_summary(g) for g in await db.scalars(query)]


@router.get("/categories")
async def categories(db: DbSession, user: AnyUser) -> list[str]:
    query = select(Guide.category).where(Guide.category.is_not(None)).distinct().order_by(Guide.category)
    if not _is_admin(user):
        query = query.where(Guide.audience == EVERYONE)
    return [c for c in await db.scalars(query) if c]


@router.get("/export")
async def export_guides(request: Request, db: DbSession, admin: AdminUser, settings: AppSettings) -> Response:
    """Every guide and runbook with its pictures, as one .zip another environment's portal imports."""
    rows = list(await db.scalars(select(Guide).order_by(Guide.slug)))
    originals: dict[int, list[tuple[str, bytes]]] = {}
    for kept in await db.scalars(select(GuideFile).order_by(GuideFile.id)):
        originals.setdefault(kept.guide_id, []).append((kept.filename, kept.data))
    images = {
        image.id: (image.filename, image.data)
        for image in await db.scalars(select(GuideImage).where(GuideImage.guide_id.is_not(None)))
    }
    now = datetime.now(UTC)
    content = guides.export_zip(
        [
            guides.ExportedGuide(
                g.slug,
                g.title,
                g.summary,
                g.audience,
                g.category,
                list(g.tags or []),
                g.body,
                originals.get(g.id, []),
            )
            for g in rows
        ],
        images,
        settings.portal_name or settings.portal_environment or "ES Manager",
        now.isoformat(),
    )
    record(
        db,
        "guide.export",
        user=admin,
        target_type="guide",
        details={"guides": len(rows)},
        ip=client_ip(request),
    )
    await db.commit()
    name = f"esm-guides-{settings.portal_environment or 'portal'}-{now:%Y%m%d}.zip"
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/import")
async def import_guides(
    body: GuideImportIn, request: Request, db: DbSession, admin: AdminUser
) -> GuideImportOut:
    """Markdown or text files, or .zip archives (Markdown with its pictures, or another portal's export)."""
    files: list[tuple[str, bytes]] = []
    for item in body.files:
        try:
            files.append((item.name, base64.b64decode(item.data, validate=True)))
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("{file}: could not be read", file=item.name)
            ) from exc
    if sum(len(data) for _, data in files) > guides.MAX_IMPORT:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, t("Import at most {size} MB at once", size=50))
    try:
        result = guides.read_files(files, category=body.category)
    except guides.ImportError_ as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    now = datetime.now(UTC)
    out: list[GuideImported] = []
    for imported in result.guides:
        base = guides.slugify(
            imported.slug or imported.source.rsplit("/", 1)[-1].rsplit(".", 1)[0] or imported.title
        )
        existing = await db.scalar(select(Guide).where(Guide.slug == base)) if body.replace else None
        guide = existing or Guide(slug=await _unique_slug(db, base), created_by=admin.username, version=0)
        if existing is None:
            db.add(guide)
        guide.title = imported.title
        guide.summary = imported.summary if imported.summary is not None else guide.summary
        guide.audience = imported.audience or body.audience
        guide.category = imported.category or guide.category
        guide.tags = _clean_tags(imported.tags) or list(guide.tags or [])
        guide.version = (guide.version or 0) + 1
        guide.updated_at, guide.updated_by = now, admin.username
        await db.flush()
        urls: dict[str, str] = {}
        for link, picture in imported.images.items():
            image = GuideImage(
                guide_id=guide.id,
                filename=picture.filename[:200],
                content_type=picture.content_type,
                data=picture.data,
                created_by=admin.username,
            )
            db.add(image)
            await db.flush()
            urls[link] = guides.image_url(image.id)
        guide.body = guides.replace_images(imported.body, urls)
        db.add(_revision(guide, admin.username))
        for original in imported.originals:  # the Word file it came from: replaces an older one of that name
            await db.execute(
                delete(GuideFile).where(
                    GuideFile.guide_id == guide.id, GuideFile.filename == original.filename
                )
            )
            db.add(
                GuideFile(
                    guide_id=guide.id,
                    filename=original.filename[:200],
                    content_type=original.content_type,
                    size=len(original.data),
                    data=original.data,
                    created_by=admin.username,
                )
            )
        out.append(
            GuideImported(
                slug=guide.slug,
                title=guide.title,
                source=imported.source,
                updated=existing is not None,
                missing_images=imported.missing,
            )
        )
    record(
        db,
        "guide.import",
        user=admin,
        target_type="guide",
        details={"files": [f.name for f in body.files], "guides": [g.slug for g in out]},
        ip=client_ip(request),
    )
    await db.commit()
    return GuideImportOut(guides=out, skipped=result.skipped)


@router.get("/images/{image_id}")
async def image(image_id: int, db: DbSession, user: AnyUser) -> Response:
    picture = await db.get(GuideImage, image_id)
    if picture is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Picture not found"))
    if picture.guide_id is not None and not _is_admin(user):
        guide = await db.get(Guide, picture.guide_id)
        if guide is None or guide.audience != EVERYONE:
            raise HTTPException(status.HTTP_404_NOT_FOUND, t("Picture not found"))
    elif picture.guide_id is None and not _is_admin(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Picture not found"))
    return Response(
        picture.data, media_type=picture.content_type, headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/{slug}/files/{file_id}")
async def download_file(slug: str, file_id: int, db: DbSession, user: AnyUser) -> Response:
    """The Word file a guide was made from."""
    guide = await _visible(db, user, slug)
    kept = await db.get(GuideFile, file_id)
    if kept is None or kept.guide_id != guide.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("File not found"))
    ascii_name = kept.filename.encode("ascii", "ignore").decode() or "guide.docx"
    disposition = (
        f"attachment; filename=\"{ascii_name.replace('"', '')}\"; filename*=UTF-8''{quote(kept.filename)}"
    )
    return Response(kept.data, media_type=kept.content_type, headers={"Content-Disposition": disposition})


@router.delete("/{slug}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(slug: str, file_id: int, request: Request, db: DbSession, admin: AdminUser) -> None:
    guide = await _visible(db, admin, slug)
    kept = await db.get(GuideFile, file_id)
    if kept is None or kept.guide_id != guide.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("File not found"))
    record(
        db,
        "guide.file_delete",
        user=admin,
        target_type="guide",
        target_id=guide.id,
        details={"slug": slug, "file": kept.filename},
        ip=client_ip(request),
    )
    await db.delete(kept)
    await db.commit()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_guide(body: GuideIn, request: Request, db: DbSession, admin: AdminUser) -> GuideOut:
    now = datetime.now(UTC)
    guide = Guide(
        slug=await _unique_slug(db, guides.slugify(body.title)),
        title=body.title.strip(),
        summary=(body.summary or "").strip() or None,
        body=body.body,
        audience=body.audience,
        category=(body.category or "").strip() or None,
        tags=_clean_tags(body.tags),
        version=1,
        created_by=admin.username,
        updated_at=now,
        updated_by=admin.username,
    )
    db.add(guide)
    await db.flush()
    db.add(_revision(guide, admin.username))
    await _attach_images(db, guide)
    record(
        db,
        "guide.create",
        user=admin,
        target_type="guide",
        target_id=guide.id,
        details={"slug": guide.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return await _guide_out(db, guide)


@router.get("/{slug}")
async def get_guide(slug: str, db: DbSession, user: AnyUser) -> GuideOut:
    return await _guide_out(db, await _visible(db, user, slug))


@router.put("/{slug}")
async def update_guide(
    slug: str, body: GuideIn, request: Request, db: DbSession, admin: AdminUser
) -> GuideOut:
    guide = await _visible(db, admin, slug)
    if body.version is not None and body.version != guide.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t(
                "{user} saved this guide while you were editing it: copy your text, reload, and edit again.",
                user=guide.updated_by or "?",
            ),
        )
    guide.title = body.title.strip()
    guide.summary = (body.summary or "").strip() or None
    guide.body = body.body
    guide.audience = body.audience
    guide.category = (body.category or "").strip() or None
    guide.tags = _clean_tags(body.tags)
    guide.version += 1
    guide.updated_at, guide.updated_by = datetime.now(UTC), admin.username
    db.add(_revision(guide, admin.username))
    await _attach_images(db, guide)
    record(
        db,
        "guide.update",
        user=admin,
        target_type="guide",
        target_id=guide.id,
        details={"slug": slug, "version": guide.version},
        ip=client_ip(request),
    )
    await db.commit()
    return await _guide_out(db, guide)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_guide(slug: str, request: Request, db: DbSession, admin: AdminUser) -> None:
    guide = await _visible(db, admin, slug)
    record(
        db,
        "guide.delete",
        user=admin,
        target_type="guide",
        target_id=guide.id,
        details={"slug": slug, "title": guide.title},
        ip=client_ip(request),
    )
    await db.execute(delete(GuideImage).where(GuideImage.guide_id == guide.id))
    await db.delete(guide)
    await db.commit()


@router.get("/{slug}/versions")
async def versions(slug: str, db: DbSession, admin: AdminUser) -> list[GuideVersion]:
    guide = await _visible(db, admin, slug)
    rows = await db.scalars(
        select(GuideRevision).where(GuideRevision.guide_id == guide.id).order_by(GuideRevision.version.desc())
    )
    return [GuideVersion.model_validate(r, from_attributes=True) for r in rows]


@router.get("/{slug}/versions/{version}")
async def version_detail(slug: str, version: int, db: DbSession, admin: AdminUser) -> GuideVersionDetail:
    guide = await _visible(db, admin, slug)
    row = await db.scalar(
        select(GuideRevision).where(GuideRevision.guide_id == guide.id, GuideRevision.version == version)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such version"))
    return GuideVersionDetail.model_validate(row, from_attributes=True)


@router.post("/{slug}/versions/{version}/restore")
async def restore(slug: str, version: int, request: Request, db: DbSession, admin: AdminUser) -> GuideOut:
    """An earlier version becomes the newest one (nothing is lost: the versions in between stay)."""
    guide = await _visible(db, admin, slug)
    row = await db.scalar(
        select(GuideRevision).where(GuideRevision.guide_id == guide.id, GuideRevision.version == version)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such version"))
    guide.title, guide.summary, guide.body = row.title, row.summary, row.body
    guide.audience, guide.category, guide.tags = row.audience, row.category, list(row.tags or [])
    guide.version += 1
    guide.updated_at, guide.updated_by = datetime.now(UTC), admin.username
    db.add(_revision(guide, admin.username))
    record(
        db,
        "guide.restore",
        user=admin,
        target_type="guide",
        target_id=guide.id,
        details={"slug": slug, "version": version},
        ip=client_ip(request),
    )
    await db.commit()
    return await _guide_out(db, guide)


@router.post("/{slug}/images")
async def upload_image(slug: str, body: GuideImageIn, db: DbSession, admin: AdminUser) -> GuideImageOut:
    """A picture for a guide (its short name may be "new" while the guide is not saved yet)."""
    guide = None if slug == "new" else await _visible(db, admin, slug)
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, t("The picture could not be read")) from exc
    if len(data) > guides.MAX_IMAGE:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, t("A picture may be up to {size} MB", size=2))
    content_type = guides.image_type(data)
    if content_type is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, t("Pictures can be PNG, JPEG, GIF or WebP"))
    picture = GuideImage(
        guide_id=guide.id if guide else None,
        filename=body.filename.rsplit("/", 1)[-1][:200],
        content_type=content_type,
        data=data,
        created_by=admin.username,
    )
    db.add(picture)
    await db.commit()
    url = guides.image_url(picture.id)
    alt = body.filename.rsplit(".", 1)[0].replace("]", "")[:80]
    return GuideImageOut(id=picture.id, url=url, markdown=f"![{alt}]({url})")
