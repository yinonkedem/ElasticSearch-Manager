"""Guides and runbooks: Markdown written in the portal or imported from files, moved between the environments'
portals as a .zip (Markdown files, their pictures, and a manifest).

Pictures live in the database and are served by the portal (`/api/guides/images/<id>`): nothing in a guide is
loaded from another server.
"""

import io
import json
import posixpath
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Any

from esm import docx
from esm.i18n import t

IMAGE_TYPES = {  # the formats a browser shows safely, recognised by their first bytes
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),
}
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
TEXT_SUFFIXES = (".md", ".markdown", ".txt")
WORD_SUFFIX = ".docx"
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_IMAGE = 2 * 1024 * 1024
MAX_ORIGINAL = 20 * 1024 * 1024  # a Word file kept with its guide
MAX_TEXT = 1024 * 1024
MAX_IMPORT = 50 * 1024 * 1024  # all files of one import, unpacked
MAX_FILES = 500
RESERVED = frozenset({"new", "export", "import", "images", "categories"})  # page and API paths
IMAGE_LINK = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)(?P<title>\s+\"[^\"]*\")?\)")
H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$")
MANIFEST = "manifest.json"
FORMAT = "esm-guides"


def slugify(text: str, fallback: str = "guide") -> str:
    """ "How to install Filebeat" -> "how-to-install-filebeat"; a Hebrew title gets the fallback."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:100].strip("-")
    return slug if slug and slug not in RESERVED else fallback


def image_type(data: bytes) -> str | None:
    for content_type, magics in IMAGE_TYPES.items():
        if any(data.startswith(m) for m in magics):
            if content_type == "image/webp" and data[8:12] != b"WEBP":
                continue
            return content_type
    return None


def split_title(markdown: str, fallback: str) -> tuple[str, str]:
    """The first-level heading at the top becomes the title and leaves the body (the page shows it above)."""
    lines = markdown.lstrip("\ufeff").splitlines()
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        match = H1.match(line)
        if match:
            return match[1].strip()[:200], "\n".join(lines[i + 1 :]).strip("\n")
        break
    return fallback[:200], "\n".join(lines).strip("\n")


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1255", "latin-1"):  # cp1255: Hebrew text saved on Windows
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def image_url(image_id: int) -> str:
    return f"/api/guides/images/{image_id}"


IMAGE_URL = re.compile(r"^/api/guides/images/(\d+)$")


@dataclass
class ImportedImage:
    path: str  # inside the archive
    filename: str
    content_type: str
    data: bytes


@dataclass
class ImportedFile:
    filename: str
    content_type: str
    data: bytes


@dataclass
class ImportedGuide:
    source: str  # the file it came from
    title: str
    body: str
    slug: str | None = None
    summary: str | None = None
    audience: str | None = None
    category: str | None = None
    tags: list[str] = field(default_factory=list)
    images: dict[str, ImportedImage] = field(default_factory=dict)  # the link in the body -> the picture
    missing: list[str] = field(default_factory=list)  # pictures the body links to that the files do not have
    originals: list[ImportedFile] = field(default_factory=list)  # the Word file it was made from


@dataclass
class ImportResult:
    guides: list[ImportedGuide]
    skipped: list[str]  # files that are neither text nor pictures


class ImportError_(ValueError):
    pass


def _entries(name: str, data: bytes) -> dict[str, bytes]:
    """The files of one upload: a .zip opened in memory (nothing is written to disk), or the file itself."""
    if not name.lower().endswith(".zip"):
        return {posixpath.basename(name.replace("\\", "/")): data}
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportError_(t("{file}: not a valid .zip", file=name)) from exc
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES:
        raise ImportError_(t("{file}: more than {count} files", file=name, count=MAX_FILES))
    if sum(i.file_size for i in infos) > MAX_IMPORT:
        raise ImportError_(
            t("{file}: more than {size} MB unpacked", file=name, size=MAX_IMPORT // (1024 * 1024))
        )
    out: dict[str, bytes] = {}
    for info in infos:
        path = posixpath.normpath(info.filename.replace("\\", "/")).lstrip("/")
        if path.startswith("..") or "/__MACOSX/" in f"/{path}" or posixpath.basename(path).startswith("."):
            continue
        out[path] = archive.read(info)
    return out


def read_files(files: list[tuple[str, bytes]], *, category: str | None = None) -> ImportResult:
    """Guides from uploaded .md, .txt and .docx files and .zip archives (Markdown or Word files with their
    pictures, or an export of another portal, whose manifest keeps titles, audiences, categories and tags)."""
    entries: dict[str, bytes] = {}
    for name, data in files:
        entries.update(_entries(name, data))
    manifests = {path: content for path, content in entries.items() if posixpath.basename(path) == MANIFEST}
    described: dict[str, dict[str, Any]] = {}
    for path, content in manifests.items():
        try:
            manifest = json.loads(content)
        except ValueError:
            continue
        if manifest.get("format") == FORMAT:
            base = posixpath.dirname(path)
            for item in manifest.get("guides") or []:
                if isinstance(item, dict) and item.get("file"):
                    described[posixpath.normpath(posixpath.join(base, str(item["file"])))] = item
    # Files an export keeps with its guides (the Word originals): attached, not imported as guides.
    attached = {
        posixpath.normpath(posixpath.join(posixpath.dirname(path), str(name)))
        for path, content in manifests.items()
        for item in (_manifest_items(content) or [])
        for name in item.get("files") or []
    }
    guides: list[ImportedGuide] = []
    skipped: list[str] = []
    for path, content in sorted(entries.items()):
        lower = path.lower()
        if posixpath.basename(path) == MANIFEST or lower.endswith(IMAGE_SUFFIXES) or path in attached:
            continue
        if lower.endswith(WORD_SUFFIX):
            guides.append(_from_word(path, content, category))
            continue
        if not lower.endswith(TEXT_SUFFIXES):
            skipped.append(path)
            continue
        if len(content) > MAX_TEXT:
            raise ImportError_(t("{file}: larger than {size} KB", file=path, size=MAX_TEXT // 1024))
        text = decode_text(content).replace("\r\n", "\n")
        name = posixpath.splitext(posixpath.basename(path))[0]
        item = described.get(path, {})
        title, body = split_title(
            text, str(item.get("title") or name.replace("-", " ").replace("_", " ").strip())
        )
        if item.get("title"):
            title = str(item["title"])[:200]
        folder = posixpath.dirname(path).split("/")[0] if "/" in path else ""
        guide = ImportedGuide(
            source=path,
            title=title,
            body=body,
            slug=str(item["slug"]) if item.get("slug") else None,
            summary=str(item["summary"])[:500] if item.get("summary") else None,
            audience=str(item["audience"]) if item.get("audience") in ("everyone", "team") else None,
            category=(str(item["category"]) if item.get("category") else None)
            or category
            or (folder or None),
            tags=[str(t)[:40] for t in item.get("tags") or []][:20],
        )
        for name in item.get("files") or []:
            kept = posixpath.normpath(posixpath.join(posixpath.dirname(path), "..", str(name)))
            for candidate in (kept, posixpath.normpath(str(name))):
                if candidate in entries:
                    guide.originals.append(
                        ImportedFile(posixpath.basename(candidate), _file_type(candidate), entries[candidate])
                    )
                    break
        for match in IMAGE_LINK.finditer(body):
            src = match["src"]
            if re.match(r"^[a-z]+:", src) or src.startswith(("/", "#")):
                continue  # a link to the portal itself, or to somewhere else: left as it is
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), src))
            picture = entries.get(resolved)
            content_type = image_type(picture) if picture else None
            if picture and content_type and len(picture) <= MAX_IMAGE:
                guide.images[src] = ImportedImage(
                    resolved, posixpath.basename(resolved), content_type, picture
                )
            elif src not in guide.missing:
                guide.missing.append(src)
        guides.append(guide)
    return ImportResult(guides, skipped)


def _manifest_items(content: bytes) -> list[dict[str, Any]] | None:
    try:
        manifest = json.loads(content)
    except ValueError:
        return None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        return None
    return [item for item in manifest.get("guides") or [] if isinstance(item, dict)]


def _file_type(name: str) -> str:
    return WORD_TYPE if name.lower().endswith(WORD_SUFFIX) else "application/octet-stream"


def _from_word(path: str, content: bytes, category: str | None) -> ImportedGuide:
    """A guide from a Word document: its text as Markdown, its pictures, and the document kept as it is."""
    if len(content) > MAX_ORIGINAL:
        raise ImportError_(t("{file}: larger than {size} MB", file=path, size=MAX_ORIGINAL // (1024 * 1024)))
    try:
        result = docx.to_markdown(content)
    except docx.DocxError as exc:
        raise ImportError_(t("{file}: could not be read as a Word document", file=path)) from exc
    name = posixpath.splitext(posixpath.basename(path))[0]
    folder = posixpath.dirname(path).split("/")[0] if "/" in path else ""
    guide = ImportedGuide(
        source=path,
        title=(result.title or name.replace("-", " ").replace("_", " ").strip())[:200],
        body=result.markdown,
        category=category or folder or None,
        originals=[ImportedFile(posixpath.basename(path), WORD_TYPE, content)],
    )
    for link, picture in result.images.items():
        content_type = image_type(picture)
        if content_type and len(picture) <= MAX_IMAGE:
            guide.images[link] = ImportedImage(link, posixpath.basename(link), content_type, picture)
        elif link not in guide.missing:
            guide.missing.append(link)  # EMF, TIFF or too large: the page shows its name instead
    return guide


def replace_images(body: str, urls: dict[str, str]) -> str:
    """Point the picture links of a body at their new addresses (links not in `urls` stay as they are)."""

    def swap(match: re.Match[str]) -> str:
        new = urls.get(match["src"])
        return f"![{match['alt']}]({new}{match['title'] or ''})" if new else match[0]

    return IMAGE_LINK.sub(swap, body)


def image_ids(body: str) -> list[int]:
    """The portal pictures a body shows."""
    return [int(m[1]) for m in (IMAGE_URL.match(link["src"]) for link in IMAGE_LINK.finditer(body)) if m]


@dataclass
class ExportedGuide:
    slug: str
    title: str
    summary: str | None
    audience: str
    category: str | None
    tags: list[str]
    body: str
    files: list[tuple[str, bytes]] = field(default_factory=list)  # (file name, content): Word originals


def export_zip(
    guides: list[ExportedGuide], images: dict[int, tuple[str, bytes]], portal: str, when: str
) -> bytes:
    """One .zip a portal of another environment imports as it is: guides/<slug>.md (each starting with its
    title), images/<id>-<name>, and manifest.json with what Markdown does not hold."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        items = []
        for guide in guides:
            files: dict[str, str] = {}
            for image_id in image_ids(guide.body):
                if image_id in images:
                    name, data = images[image_id]
                    target = f"images/{image_id}-{posixpath.basename(name)}"
                    files[image_url(image_id)] = f"../{target}"
                    if target not in archive.namelist():
                        archive.writestr(target, data)
            file = f"guides/{guide.slug}.md"
            archive.writestr(file, f"# {guide.title}\n\n{replace_images(guide.body, files)}\n")
            kept = []
            for filename, data in guide.files:
                target = f"files/{guide.slug}/{posixpath.basename(filename)}"
                if target not in archive.namelist():
                    archive.writestr(target, data)
                kept.append(target)
            items.append(
                {
                    "file": file,
                    "slug": guide.slug,
                    "title": guide.title,
                    "summary": guide.summary,
                    "audience": guide.audience,
                    "category": guide.category,
                    "tags": guide.tags,
                    "files": kept,
                }
            )
        manifest = {"format": FORMAT, "version": 1, "portal": portal, "exported_at": when, "guides": items}
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
    return buffer.getvalue()
