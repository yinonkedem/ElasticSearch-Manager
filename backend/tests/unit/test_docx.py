"""Word documents become guides: headings, formatting, lists with levels, code, tables, links and pictures."""

import io
import zipfile

import pytest

from esm.docx import DocxError, to_markdown

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
)
STYLES = f"""<w:styles {NS}>
  <w:style w:styleId="Title"><w:name w:val="Title"/></w:style>
  <w:style w:styleId="1"><w:name w:val="heading 1"/></w:style>
  <w:style w:styleId="Code"><w:name w:val="Code"/></w:style>
</w:styles>"""
NUMBERING = f"""<w:numbering {NS}>
  <w:abstractNum w:abstractNumId="0">
    <w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl>
    <w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/></w:lvl>
  </w:abstractNum>
  <w:num w:numId="5"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>"""
RELS = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Target="https://kibana.local/app/logs" TargetMode="External"/>
  <Relationship Id="rId2" Target="media/image1.png"/>
</Relationships>"""


def p(content: str, style: str | None = None, num: tuple[int, int] | None = None) -> str:
    props = ""
    if style or num:
        props = "<w:pPr>"
        props += f'<w:pStyle w:val="{style}"/>' if style else ""
        props += f'<w:numPr><w:ilvl w:val="{num[1]}"/><w:numId w:val="{num[0]}"/></w:numPr>' if num else ""
        props += "</w:pPr>"
    return f"<w:p>{props}{content}</w:p>"


def r(text: str, props: str = "") -> str:
    return f'<w:r>{f"<w:rPr>{props}</w:rPr>" if props else ""}<w:t xml:space="preserve">{text}</w:t></w:r>'


BODY = "".join(
    [
        p(r("Send logs with Logstash"), "Title"),
        '<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/></w:docPartObj></w:sdtPr>'
        f"<w:sdtContent>{p(r('Contents 1'))}</w:sdtContent></w:sdt>",
        p(r("Before you start"), "1"),
        p(
            r("Ask for a ")
            + r("firewall", "<w:b/>")
            + r(" rule to port ")
            + r("9200", '<w:rFonts w:ascii="Consolas"/>')
            + r(", then open ")
            + f'<w:hyperlink r:id="rId1">{r("Kibana", "<w:i/>")}</w:hyperlink>'
            + r(".")
        ),
        p(r("Open a ticket"), num=(5, 0)),
        p(r("Wait for the FW team"), num=(5, 1)),
        p(r("Create the pipeline"), num=(5, 0)),
        p(r("PUT _logstash/pipeline/orders"), "Code"),
        p(r('{ "pipeline": "input {}" }'), "Code"),
        "<w:tbl><w:tr><w:tc>" + p(r("Port")) + "</w:tc><w:tc>" + p(r("Why")) + "</w:tc></w:tr>"
        "<w:tr><w:tc>" + p(r("9200")) + "</w:tc><w:tc>" + p(r("HTTPS | API")) + "</w:tc></w:tr></w:tbl>",
        p(
            '<w:r><w:drawing><wp:inline><wp:docPr id="1" name="x" descr="the rule"/>'
            '<a:graphic><a:graphicData><a:blip r:embed="rId2"/></a:graphicData></a:graphic>'
            "</wp:inline></w:drawing></w:r>"
        ),
        p(r("1. is not a list here")),
        p(r("פותחים קריאה לצוות ה-FW")),
    ]
)


def docx(body: str = BODY, extra: dict[str, bytes] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}</w:body></w:document>")
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("word/_rels/document.xml.rels", RELS)
        z.writestr("word/media/image1.png", PNG)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buffer.getvalue()


def test_a_word_document_becomes_markdown() -> None:
    result = to_markdown(docx())
    assert result.title == "Send logs with Logstash"
    md = result.markdown
    assert "Contents 1" not in md  # Word's table of contents is left out
    assert "## Before you start" in md
    assert (
        "Ask for a **firewall** rule to port `9200`, then open [*Kibana*](https://kibana.local/app/logs)."
        in md
    )
    assert "1. Open a ticket\n  - Wait for the FW team\n1. Create the pipeline" in md
    assert '```\nPUT _logstash/pipeline/orders\n{ "pipeline": "input {}" }\n```' in md
    assert "| Port | Why |\n|---|---|\n| 9200 | HTTPS \\| API |" in md
    assert "![the rule](media/image1.png)" in md and result.images == {"media/image1.png": PNG}
    assert "1\\. is not a list here" in md
    assert "פותחים קריאה לצוות ה-FW" in md


def test_documents_that_are_not_word_or_declare_entities_are_refused() -> None:
    with pytest.raises(DocxError):
        to_markdown(b"not a zip")
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><w:document xmlns:w="x"/>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", bomb)
    with pytest.raises(DocxError):
        to_markdown(buffer.getvalue())
