"""Word documents (.docx) as Markdown, for guides made from existing documentation.

Reads the document itself (word/document.xml) with the standard library: headings, paragraphs, bold, italic,
strikethrough, code (monospace fonts or code styles), bulleted and numbered lists with their levels, tables,
quotes, links, line breaks and pictures. Word's own table of contents, headers, footers, comments and text
boxes are left out. A document's title (its Title style, or its first top heading) becomes the guide's title.
"""

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
V = "{urn:schemas-microsoft-com:vml}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"

MONOSPACE = (
    "consolas",
    "courier",
    "lucida console",
    "menlo",
    "monaco",
    "source code",
    "cascadia",
    "fira code",
)
CODE_STYLES = ("code", "html preformatted", "plain text", "source")
QUOTE_STYLES = ("quote", "intense quote", "block text")
MAX_DOCX = 30 * 1024 * 1024  # unpacked


class DocxError(ValueError):
    """Not a Word document this converter can read."""


@dataclass
class DocxResult:
    title: str | None
    markdown: str
    images: dict[str, bytes] = field(default_factory=dict)  # the link in the Markdown -> the picture


@dataclass
class _Run:
    text: str
    bold: bool = False
    italic: bool = False
    strike: bool = False
    code: bool = False
    link: str | None = None

    def same_style(self, other: "_Run") -> bool:
        return (self.bold, self.italic, self.strike, self.code, self.link) == (
            other.bold,
            other.italic,
            other.strike,
            other.code,
            other.link,
        )


def _on(element: ET.Element | None) -> bool:
    """A toggle property such as <w:b/> or <w:b w:val="false"/>."""
    return element is not None and element.get(f"{W}val", "true").lower() not in ("0", "false", "off", "none")


def _escape(text: str) -> str:
    """Plain text that Markdown shows as it is."""
    text = re.sub(r"([\\`*\[\]])", r"\\\1", text)
    return re.sub(r"(?<![\w])_|_(?![\w])", r"\\_", text)


def _code_span(text: str) -> str:
    fence = "``" if "`" in text else "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


class _Document:
    def __init__(self, data: bytes) -> None:
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise DocxError("not a .docx file") from exc
        if sum(i.file_size for i in self.zip.infolist()) > MAX_DOCX:
            raise DocxError("too large when unpacked")
        names = set(self.zip.namelist())
        if "word/document.xml" not in names:
            raise DocxError("not a Word document")
        self.rels = self._rels(names)
        self.styles = self._styles(names)
        self.numbering = self._numbering(names)
        self.images: dict[str, bytes] = {}

    def _xml(self, name: str) -> ET.Element:
        data = self.zip.read(name)
        # Word's XML never declares entities: refusing any declaration rules out entity expansion attacks.
        if re.search(rb"<!(DOCTYPE|ENTITY)", data, re.IGNORECASE):
            raise DocxError("the document holds XML declarations Word does not write")
        return ET.fromstring(data)  # noqa: S314 (no DOCTYPE or ENTITY, checked above)

    def _rels(self, names: set[str]) -> dict[str, tuple[str, str]]:
        """Relationship id -> (target, mode)."""
        name = "word/_rels/document.xml.rels"
        if name not in names:
            return {}
        return {
            rel.get("Id", ""): (rel.get("Target", ""), rel.get("TargetMode", ""))
            for rel in self._xml(name).iter(f"{PACKAGE}Relationship")
        }

    def _styles(self, names: set[str]) -> dict[str, tuple[str, int | None]]:
        """Style id -> (lower-case name, outline level); built-in names are English in any language."""
        if "word/styles.xml" not in names:
            return {}
        out: dict[str, tuple[str, int | None]] = {}
        for style in self._xml("word/styles.xml").iter(f"{W}style"):
            named = style.find(f"{W}name")
            name = named.get(f"{W}val", "") if named is not None else ""
            level = style.find(f"{W}pPr/{W}outlineLvl")
            out[style.get(f"{W}styleId", "")] = (
                name.lower(),
                int(level.get(f"{W}val", "0")) if level is not None else None,
            )
        return out

    def _numbering(self, names: set[str]) -> dict[tuple[str, int], bool]:
        """(list id, level) -> numbered (True) or bulleted (False)."""
        if "word/numbering.xml" not in names:
            return {}
        root = self._xml("word/numbering.xml")
        abstract: dict[str, dict[int, bool]] = {}
        for node in root.iter(f"{W}abstractNum"):
            levels = {}
            for lvl in node.iter(f"{W}lvl"):
                fmt = lvl.find(f"{W}numFmt")
                levels[int(lvl.get(f"{W}ilvl", "0"))] = fmt is not None and fmt.get(f"{W}val") != "bullet"
            abstract[node.get(f"{W}abstractNumId", "")] = levels
        out: dict[tuple[str, int], bool] = {}
        for num in root.iter(f"{W}num"):
            ref = num.find(f"{W}abstractNumId")
            levels = abstract.get(ref.get(f"{W}val", "") if ref is not None else "", {})
            for level, numbered in levels.items():
                out[(num.get(f"{W}numId", ""), level)] = numbered
        return out

    # ------------------------------------------------------------------ runs
    def _picture(self, rel_id: str, alt: str) -> str:
        target, _ = self.rels.get(rel_id, ("", ""))
        if not target:
            return ""
        path = posixpath.normpath(posixpath.join("word", target))
        try:
            data = self.zip.read(path)
        except KeyError:
            return ""
        link = posixpath.relpath(path, "word")
        self.images[link] = data
        return f"![{_escape(alt)}]({link})"

    def _runs(self, parent: ET.Element, link: str | None = None) -> list[_Run | str]:
        """The text of a paragraph as runs, and pictures as ready Markdown."""
        out: list[_Run | str] = []
        for child in parent:
            tag = child.tag
            if tag == f"{W}hyperlink":
                rel = child.get(f"{R}id")
                target = self.rels.get(rel, ("", ""))[0] if rel else ""
                out += self._runs(child, target if re.match(r"^(https?:|mailto:)", target or "") else None)
            elif tag in (f"{W}smartTag", f"{W}ins", f"{W}fldSimple", f"{W}customXml", f"{W}sdtContent"):
                out += self._runs(child, link)
            elif tag == f"{W}sdt":
                content = child.find(f"{W}sdtContent")
                if content is not None:
                    out += self._runs(content, link)
            elif tag == f"{MC}AlternateContent":
                choice = child.find(f"{MC}Choice")
                fallback = child.find(f"{MC}Fallback")
                chosen = choice if choice is not None and choice.find(f".//{A}blip") is not None else fallback
                if chosen is not None:
                    out += self._runs(chosen, link)
            elif tag == f"{W}r":
                out += self._run(child, link)
        return out

    def _run(self, run: ET.Element, link: str | None) -> list[_Run | str]:
        props = run.find(f"{W}rPr")
        style = ""
        bold = italic = strike = code = False
        if props is not None:
            bold = _on(props.find(f"{W}b"))
            italic = _on(props.find(f"{W}i"))
            strike = _on(props.find(f"{W}strike")) or _on(props.find(f"{W}dstrike"))
            fonts = props.find(f"{W}rFonts")
            font = (fonts.get(f"{W}ascii") or fonts.get(f"{W}hAnsi") or "") if fonts is not None else ""
            ref = props.find(f"{W}rStyle")
            style = self.styles.get(ref.get(f"{W}val", ""), ("", None))[0] if ref is not None else ""
            code = font.lower().startswith(MONOSPACE) or any(s in style for s in CODE_STYLES)
        out: list[_Run | str] = []
        for part in run:
            if part.tag == f"{W}t":
                out.append(_Run(part.text or "", bold, italic, strike, code, link))
            elif part.tag == f"{W}tab":
                out.append(_Run("\t" if code else " ", bold, italic, strike, code, link))
            elif part.tag in (f"{W}br", f"{W}cr") and part.get(f"{W}type") not in ("page", "column"):
                out.append(_Run("\n", bold, italic, strike, code, link))
            elif part.tag == f"{W}noBreakHyphen":
                out.append(_Run("-", bold, italic, strike, code, link))
            elif part.tag == f"{W}drawing":
                blip = part.find(f".//{A}blip")
                doc = part.find(f".//{WP}docPr")
                alt = (doc.get("descr") or doc.get("title") or "") if doc is not None else ""
                if blip is not None:
                    out.append(self._picture(blip.get(f"{R}embed", ""), alt or "picture"))
            elif part.tag == f"{W}pict":
                data = part.find(f".//{V}imagedata")
                if data is not None:
                    out.append(self._picture(data.get(f"{R}id", ""), "picture"))
            elif part.tag == f"{MC}AlternateContent":
                out += self._run(part, link)
        return out

    # ------------------------------------------------------------------ paragraphs
    def _inline(self, runs: list[_Run | str]) -> str:
        """Runs as inline Markdown: runs of the same style together, spaces kept outside the markers."""
        merged: list[_Run | str] = []
        for run in runs:
            last = merged[-1] if merged else None
            if isinstance(run, _Run) and isinstance(last, _Run) and last.same_style(run):
                last.text += run.text
            elif isinstance(run, _Run):
                merged.append(_Run(run.text, run.bold, run.italic, run.strike, run.code, run.link))
            else:
                merged.append(run)
        out = []
        for run in merged:
            if isinstance(run, str):
                out.append(run)
                continue
            for n, line in enumerate(run.text.split("\n")):
                if n:
                    out.append("\n")  # a line break inside the paragraph
                core = line.strip()
                if not core:
                    out.append(line)
                    continue
                lead, trail = line[: len(line) - len(line.lstrip())], line[len(line.rstrip()) :]
                text = _code_span(core) if run.code else _escape(core)
                if not run.code:
                    if run.bold and run.italic:
                        text = f"***{text}***"
                    elif run.bold:
                        text = f"**{text}**"
                    elif run.italic:
                        text = f"*{text}*"
                    if run.strike:
                        text = f"~~{text}~~"
                if run.link:
                    target = run.link.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
                    text = f"[{text}]({target})"
                out.append(f"{lead}{text}{trail}")
        return "".join(out).strip()

    def _paragraph_style(self, paragraph: ET.Element) -> tuple[str, int | None]:
        props = paragraph.find(f"{W}pPr")
        ref = props.find(f"{W}pStyle") if props is not None else None
        name, level = self.styles.get(ref.get(f"{W}val", ""), ("", None)) if ref is not None else ("", None)
        own = props.find(f"{W}outlineLvl") if props is not None else None
        if own is not None:
            level = int(own.get(f"{W}val", "9"))
        return name, level

    def _list(self, paragraph: ET.Element, style: str) -> tuple[int, bool] | None:
        """(level, numbered) of a list paragraph."""
        props = paragraph.find(f"{W}pPr")
        num = props.find(f"{W}numPr") if props is not None else None
        if num is not None:
            ident = num.find(f"{W}numId")
            level = num.find(f"{W}ilvl")
            num_id = ident.get(f"{W}val", "0") if ident is not None else "0"
            depth = int(level.get(f"{W}val", "0")) if level is not None else 0
            if num_id != "0":
                return depth, self.numbering.get((num_id, depth), False)
        if style.startswith("list bullet"):
            return 0, False
        if style.startswith("list number"):
            return 0, True
        return None

    def _is_toc(self, sdt: ET.Element) -> bool:
        gallery = sdt.find(f"{W}sdtPr/{W}docPartObj/{W}docPartGallery")
        return gallery is not None and "contents" in gallery.get(f"{W}val", "").lower()

    def _table(self, table: ET.Element) -> list[str]:
        rows: list[list[str]] = []
        for row in table.iter(f"{W}tr"):
            cells: list[str] = []
            for cell in row.findall(f"{W}tc"):
                props = cell.find(f"{W}tcPr")
                merge = props.find(f"{W}vMerge") if props is not None else None
                span = props.find(f"{W}gridSpan") if props is not None else None
                continued = merge is not None and merge.get(f"{W}val", "continue") == "continue"
                text = (
                    ""
                    if continued
                    else " ".join(filter(None, (self._inline(self._runs(p)) for p in cell.iter(f"{W}p"))))
                )
                cells.append(text.replace("\n", " ").replace("|", "\\|"))
                cells += [""] * (int(span.get(f"{W}val", "1")) - 1 if span is not None else 0)
            if cells:
                rows.append(cells)
        if not rows:
            return []
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = [
            "| " + " | ".join(rows[0]) + " |",
            "|" + "---|" * width,
            *("| " + " | ".join(r) + " |" for r in rows[1:]),
        ]
        return lines

    def convert(self) -> DocxResult:
        body = self._xml("word/document.xml").find(f"{W}body")
        if body is None:
            raise DocxError("empty document")
        title: str | None = None
        blocks: list[str] = []
        code: list[str] = []  # code lines waiting to close their block
        listed = False  # the block before was a list item: items stay together

        def flush_code() -> None:
            if code:
                blocks.append("```\n" + "\n".join(code) + "\n```")
                code.clear()

        def walk(parent: ET.Element) -> None:
            nonlocal title, listed
            for node in parent:
                if node.tag == f"{W}sdt":
                    if not self._is_toc(node):
                        content = node.find(f"{W}sdtContent")
                        if content is not None:
                            walk(content)
                    continue
                if node.tag == f"{W}tbl":
                    flush_code()
                    blocks.append("\n".join(self._table(node)))
                    listed = False
                    continue
                if node.tag != f"{W}p":
                    continue
                style, level = self._paragraph_style(node)
                runs = self._runs(node)
                is_code = any(s in style for s in CODE_STYLES) or (
                    any(isinstance(r, _Run) and r.text.strip() for r in runs)
                    and all(r.code for r in runs if isinstance(r, _Run) and r.text.strip())
                    and not any(isinstance(r, str) for r in runs)
                )
                if is_code:
                    code.append("".join(r.text for r in runs if isinstance(r, _Run)))
                    listed = False
                    continue
                flush_code()
                text = self._inline(runs)
                if not text:
                    listed = False
                    continue
                if style == "title":
                    if title is None:
                        title = re.sub(r"[*_`~\\]", "", text)
                        continue
                    level = 0
                heading = re.match(r"heading (\d)", style)
                depth = (
                    int(heading[1]) if heading else (level + 1 if level is not None and level < 6 else None)
                )
                if depth is not None:
                    if title is None and depth == 1 and not blocks:
                        title = re.sub(r"[*_`~\\]", "", text)
                        continue
                    blocks.append(f"{'#' * min(depth + 1, 6)} {text}")
                    listed = False
                    continue
                item = self._list(node, style)
                if item is not None:
                    depth_, numbered = item
                    line = f"{'  ' * depth_}{'1.' if numbered else '-'} {text}"
                    if listed:
                        blocks[-1] += "\n" + line
                    else:
                        blocks.append(line)
                    listed = True
                    continue
                listed = False
                if any(s in style for s in QUOTE_STYLES):
                    blocks.append("> " + text.replace("\n", "\n> "))
                else:
                    # A paragraph that starts like Markdown (#, >, - or 1.) stays text.
                    text = re.sub(r"^(#|>|[-+] )", r"\\\1", text)
                    blocks.append(re.sub(r"^(\d+)([.)] )", r"\1\\\2", text))

        walk(body)
        flush_code()
        return DocxResult(title, "\n\n".join(blocks).strip() + "\n", self.images)


def to_markdown(data: bytes) -> DocxResult:
    """A .docx as Markdown, its title, and the pictures it shows (links relative to the document)."""
    try:
        return _Document(data).convert()
    except (ET.ParseError, KeyError) as exc:
        raise DocxError(f"could not read the document ({exc})") from exc
