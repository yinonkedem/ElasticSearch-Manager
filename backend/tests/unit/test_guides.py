"""Guides from files: titles, encodings, pictures inside .zip archives, and another portal's export."""

import io
import zipfile

import pytest

from esm import guides

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def archive(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


def test_names_titles_and_text() -> None:
    assert guides.slugify("How to install Filebeat 8.x") == "how-to-install-filebeat-8-x"
    assert guides.slugify("התקנת Metricbeat") == "metricbeat"
    assert guides.slugify("מדריך") == "guide" and guides.slugify("Import") == "guide"  # reserved paths
    assert guides.split_title("﻿# Deploy a cluster\n\nStep one", "x") == ("Deploy a cluster", "Step one")
    assert guides.split_title("No heading\n# Later", "file name") == ("file name", "No heading\n# Later")
    assert guides.decode_text("פתיחת FW".encode("cp1255")) == "פתיחת FW"  # Hebrew saved on Windows
    assert guides.image_type(PNG) == "image/png" and guides.image_type(b"<svg onload=x>") is None
    assert guides.image_type(b"RIFF\x00\x00\x00\x00WAVE") is None  # RIFF, but not WebP


def test_a_zip_of_markdown_with_its_pictures() -> None:
    data = archive(
        {
            "runbooks/logstash.md": b"# Logstash\n\nOpen the FW ![rule](img/fw.png), see ![gone](img/no.png)",
            "runbooks/img/fw.png": PNG,
            "runbooks/notes.txt": b"plain notes",
            "runbooks/tool.exe": b"MZ",
            "__MACOSX/runbooks/._logstash.md": b"junk",
            "../outside.md": b"# Outside",
        }
    )
    result = guides.read_files([("docs.zip", data)])
    by_title = {g.title: g for g in result.guides}
    assert set(by_title) == {"Logstash", "notes"} and result.skipped == ["runbooks/tool.exe"]
    logstash = by_title["Logstash"]
    assert logstash.category == "runbooks" and logstash.missing == ["img/no.png"]
    assert logstash.images["img/fw.png"].content_type == "image/png"
    body = guides.replace_images(logstash.body, {"img/fw.png": guides.image_url(7)})
    assert "![rule](/api/guides/images/7)" in body and guides.image_ids(body) == [7]


def test_an_export_comes_back_as_it_was() -> None:
    exported = guides.export_zip(
        [
            guides.ExportedGuide(
                "s3", "Connect S3", "Snapshots", "team", "Runbooks", ["s3"], "See ![x](/api/guides/images/3)"
            )
        ],
        {3: ("diagram.png", PNG)},
        "Production",
        "2026-11-19T10:00:00+00:00",
    )
    back = guides.read_files([("esm-guides.zip", exported)]).guides
    assert len(back) == 1
    guide = back[0]
    assert (guide.slug, guide.title, guide.summary, guide.audience, guide.category, guide.tags) == (
        "s3",
        "Connect S3",
        "Snapshots",
        "team",
        "Runbooks",
        ["s3"],
    )
    assert (
        list(guide.images) == ["../images/3-diagram.png"]
        and guide.images["../images/3-diagram.png"].data == PNG
    )


def test_limits() -> None:
    with pytest.raises(guides.ImportError_):
        guides.read_files([("broken.zip", b"not a zip")])
    with pytest.raises(guides.ImportError_):
        guides.read_files([("big.md", b"x" * (guides.MAX_TEXT + 1))])
