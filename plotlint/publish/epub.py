"""EPUB 3.0 builder and structural validator for PlotLint (pure stdlib + optional Pillow)."""

from __future__ import annotations

import datetime
import html
import io
import mimetypes
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._text import (
    educate,
    inline_markdown_to_xhtml,
    is_scene_break,
    split_blocks,
)
from .assemble import assemble_book

_STYLES_CSS = """@charset "utf-8";

body {
  font-family: Georgia, "Times New Roman", serif;
  line-height: 1.55;
  margin: 1.5em 1.25em;
  color: #1a1a1a;
}

h1, h2, h3 {
  font-weight: normal;
  line-height: 1.25;
}

.title-page {
  text-align: center;
  margin-top: 25%;
}

.title-page .series-badge {
  font-size: 0.9em;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: #555555;
  margin-bottom: 0.8em;
}

.title-page h1 {
  font-size: 2em;
  margin: 0.2em 0;
}

.title-page .subtitle {
  font-style: italic;
  color: #444444;
  margin: 0.4em 0 1.5em 0;
}

.title-page .author {
  font-size: 1.15em;
  margin-top: 2em;
}

.copyright-page {
  margin-top: 20%;
  font-size: 0.9em;
  color: #333333;
}

.copyright-page p {
  text-indent: 0;
  margin: 0.6em 0;
}

.chapter-header {
  text-align: center;
  margin: 2em 0 2.2em 0;
}

.chapter-number {
  font-size: 0.85em;
  letter-spacing: 0.15em;
  text-transform: uppercase;
  color: #555555;
  margin: 0 0 0.4em 0;
  text-indent: 0;
}

.chapter-title {
  font-size: 1.45em;
  margin: 0;
}

p {
  margin: 0;
  text-indent: 1.5em;
  text-align: justify;
}

p.first,
blockquote p {
  text-indent: 0;
}

p.scene-break {
  text-align: center;
  text-indent: 0;
  margin: 1.4em 0;
  letter-spacing: 0.25em;
}

blockquote {
  margin: 1em 1.8em;
  font-style: italic;
}

.about-page h1 {
  font-size: 1.4em;
  margin-bottom: 1em;
}

.about-page p {
  text-indent: 0;
  margin: 0.7em 0;
}

.cover-page {
  text-align: center;
  margin: 0;
  padding: 0;
}

.cover-page img {
  max-width: 100%;
  max-height: 100%;
}

nav#toc ol {
  list-style-type: none;
  padding-left: 0;
}

nav#toc li {
  margin: 0.45em 0;
}
"""

_CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _xhtml_doc(title: str, body_html: str, *, extra_html_attrs: str = "") -> str:
    attrs = f" {extra_html_attrs.strip()}" if extra_html_attrs.strip() else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en"{attrs}>\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_esc(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
        "</head>\n"
        "<body>\n"
        f"{body_html}\n"
        "</body>\n"
        "</html>\n"
    )


def _resolve_cover(
    cover_spec: str | None,
    book_dir: Path,
    workspace_dir: Path | None,
) -> tuple[bytes, str, str] | None:
    """Resolve and optionally downscale a cover image using Pillow if installed."""
    if not cover_spec:
        return None
    raw_path = Path(str(cover_spec))
    candidates = [raw_path] if raw_path.is_absolute() else [book_dir / raw_path]
    if not raw_path.is_absolute() and workspace_dir is not None:
        candidates.append(workspace_dir / raw_path)

    cover_file = next((p for p in candidates if p.is_file()), None)
    if cover_file is None:
        return None

    ext = cover_file.suffix.lower() or ".jpg"
    media_type, _ = mimetypes.guess_type(cover_file.name)
    if not media_type or not media_type.startswith("image/"):
        media_type = "image/png" if ext == ".png" else "image/jpeg"

    raw_bytes = cover_file.read_bytes()
    max_w, max_h = 1600, 2400

    try:
        from PIL import Image  # type: ignore[import-not-found]
    except ImportError:
        return raw_bytes, ext, media_type

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w <= max_w and h <= max_h:
                return raw_bytes, ext, media_type
            resized = img.copy()
            resized.thumbnail((max_w, max_h))
            buf = io.BytesIO()
            fmt = "PNG" if ext == ".png" else "JPEG"
            if fmt == "JPEG" and resized.mode not in ("RGB", "L"):
                resized = resized.convert("RGB")
            resized.save(buf, format=fmt)
            out_ext = ".png" if fmt == "PNG" else ".jpg"
            out_mime = "image/png" if fmt == "PNG" else "image/jpeg"
            return buf.getvalue(), out_ext, out_mime
    except Exception:
        return raw_bytes, ext, media_type


def _render_chapter_xhtml(
    chapter: dict[str, Any],
    *,
    scene_sep: str,
    smart_quotes: bool,
) -> str:
    ch_num = int(chapter["number"])
    ch_title = str(chapter.get("title") or f"Chapter {ch_num}")
    ch_title_disp = educate(ch_title) if smart_quotes else ch_title

    parts: list[str] = [
        '  <section epub:type="chapter">',
        '    <div class="chapter-header">',
        f'      <p class="chapter-number">Chapter {ch_num}</p>',
        f'      <h1 class="chapter-title">{_esc(ch_title_disp)}</h1>',
        "    </div>",
    ]

    first_para = True
    for block in split_blocks(chapter["markdown"]):
        if is_scene_break(block, scene_sep):
            sep_disp = html.escape(scene_sep.strip() or "* * *", quote=False)
            parts.append(f'    <p class="scene-break">{sep_disp}</p>')
            first_para = True
            continue

        if block.startswith("#"):
            hashes = len(block) - len(block.lstrip("#"))
            level = min(max(hashes + 1, 2), 4)
            heading_text = inline_markdown_to_xhtml(
                block.lstrip("#").strip(), smart_quotes=smart_quotes
            )
            parts.append(f"    <h{level}>{heading_text}</h{level}>")
            first_para = True
            continue

        if block.lstrip().startswith(">"):
            quote_lines = [ln.lstrip()[1:].strip() for ln in block.splitlines()]
            quote_html = inline_markdown_to_xhtml(
                " ".join(quote_lines), smart_quotes=smart_quotes
            )
            parts.append(f"    <blockquote><p>{quote_html}</p></blockquote>")
            first_para = True
            continue

        para_html = inline_markdown_to_xhtml(block, smart_quotes=smart_quotes)
        cls = ' class="first"' if first_para else ""
        parts.append(f"    <p{cls}>{para_html}</p>")
        first_para = False

    parts.append("  </section>")
    return _xhtml_doc(f"Chapter {ch_num}: {ch_title_disp}", "\n".join(parts))


def _validate_epub_archive(epub_path: Path) -> None:
    """Verify EPUB 3 zip entry ordering, uncompressed mimetype, and XML validity."""
    with zipfile.ZipFile(epub_path, "r") as zf:
        infos = zf.infolist()
        if not infos or infos[0].filename != "mimetype":
            raise RuntimeError("Invalid EPUB: 'mimetype' must be the first archive entry.")
        if infos[0].compress_type != zipfile.ZIP_STORED:
            raise RuntimeError("Invalid EPUB: 'mimetype' must use ZIP_STORED compression.")
        if zf.read("mimetype") != b"application/epub+zip":
            raise RuntimeError("Invalid EPUB: 'mimetype' content must be 'application/epub+zip'.")

        names = set(zf.namelist())
        for required in ("META-INF/container.xml", "OEBPS/content.opf", "OEBPS/toc.ncx", "OEBPS/nav.xhtml"):
            if required not in names:
                raise RuntimeError(f"Invalid EPUB: missing required entry '{required}'.")

        for name in names:
            if name.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                ET.fromstring(zf.read(name))


def build_epub(
    book_root: str | Path,
    *,
    out_path: str | Path | None = None,
    source: str = "auto",
    smart_quotes: bool = True,
    year: int | None = None,
) -> dict[str, Any]:
    """Build a compliant EPUB 3.0 archive from a PlotLint book and validate it."""
    context = ctx.load_context(book_root)
    book_dir: Path = context["book_dir"]
    ws_dir: Path | None = context["workspace"]
    book_meta: dict[str, Any] = context["book"]
    author_meta: dict[str, Any] = context["author"]
    canon: dict[str, Any] = context["canon"]
    scope = canon.get("scope") if isinstance(canon.get("scope"), dict) else {}
    scene_sep = str(scope.get("scene_separator") or "* * *")

    assembled = assemble_book(book_dir, source=source, scene_sep=scene_sep)
    book_id = str(assembled["book_id"])
    title = str(assembled["title"])
    subtitle = str(assembled.get("subtitle") or "")
    series = str(assembled.get("series") or "")
    number = assembled.get("number")
    author = str(assembled.get("author") or "Unknown Author")
    copyright_year = int(year if year is not None else assembled["year"])
    blurb = str(book_meta.get("blurb") or "").strip()

    target = Path(out_path) if out_path is not None else (book_dir / "exports" / f"{book_id}.epub")
    target.parent.mkdir(parents=True, exist_ok=True)

    title_disp = educate(title) if smart_quotes else title
    subtitle_disp = educate(subtitle) if smart_quotes else subtitle
    series_disp = educate(series) if smart_quotes else series

    book_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://plotlint.dev/books/{book_id}/{title}"))
    modified_ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    cover_info = _resolve_cover(book_meta.get("cover_path"), book_dir, ws_dir)

    # Frontmatter XHTML
    title_parts = ['  <div class="title-page">']
    if series_disp:
        badge = f"{series_disp}, Book {number}" if number is not None else series_disp
        title_parts.append(f'    <p class="series-badge">{_esc(badge)}</p>')
    title_parts.append(f"    <h1>{_esc(title_disp)}</h1>")
    if subtitle_disp:
        title_parts.append(f'    <p class="subtitle">{_esc(subtitle_disp)}</p>')
    title_parts.append(f'    <p class="author">{_esc(author)}</p>')
    title_parts.append("  </div>")
    title_xhtml = _xhtml_doc(title_disp, "\n".join(title_parts))

    copyright_parts = [
        '  <div class="copyright-page">',
        f"    <p><strong>{_esc(title_disp)}</strong></p>",
        f"    <p>Copyright &#169; {copyright_year} {_esc(author)}</p>",
        "    <p>All rights reserved.</p>",
        "  </div>",
    ]
    copyright_xhtml = _xhtml_doc("Copyright", "\n".join(copyright_parts))

    bio = str(author_meta.get("bio") or "").strip()
    about_xhtml: str | None = None
    if bio:
        bio_disp = educate(bio) if smart_quotes else bio
        about_parts = [
            '  <div class="about-page">',
            "    <h1>About the Author</h1>",
            f"    <p>{_esc(bio_disp)}</p>",
        ]
        website = str(author_meta.get("website") or "").strip()
        if website:
            about_parts.append(f"    <p>{_esc(website)}</p>")
        about_parts.append("  </div>")
        about_xhtml = _xhtml_doc("About the Author", "\n".join(about_parts))

    # Chapters
    chapter_entries: list[tuple[str, str, str, str]] = []
    for ch in assembled["chapters"]:
        ch_num = int(ch["number"])
        item_id = f"ch{ch_num:02d}"
        filename = f"{item_id}.xhtml"
        ch_title = str(ch.get("title") or f"Chapter {ch_num}")
        ch_label = f"Chapter {ch_num}: {educate(ch_title) if smart_quotes else ch_title}"
        ch_xhtml = _render_chapter_xhtml(ch, scene_sep=scene_sep, smart_quotes=smart_quotes)
        chapter_entries.append((item_id, filename, ch_label, ch_xhtml))

    # Nav & NCX
    nav_items = ['      <li><a href="title.xhtml">Title Page</a></li>']
    for _, fname, label, _ in chapter_entries:
        nav_items.append(f'      <li><a href="{_esc(fname)}">{_esc(label)}</a></li>')
    if about_xhtml is not None:
        nav_items.append('      <li><a href="about.xhtml">About the Author</a></li>')

    nav_body = "\n".join(
        [
            '  <nav epub:type="toc" id="toc">',
            "    <h1>Table of Contents</h1>",
            "    <ol>",
            *nav_items,
            "    </ol>",
            "  </nav>",
        ]
    )
    nav_xhtml = _xhtml_doc("Table of Contents", nav_body)

    ncx_points: list[str] = []
    play_order = 1
    ncx_points.append(
        f'    <navPoint id="navPoint-{play_order}" playOrder="{play_order}">\n'
        f"      <navLabel><text>Title Page</text></navLabel>\n"
        f'      <content src="title.xhtml"/>\n'
        f"    </navPoint>"
    )
    for _, fname, label, _ in chapter_entries:
        play_order += 1
        ncx_points.append(
            f'    <navPoint id="navPoint-{play_order}" playOrder="{play_order}">\n'
            f"      <navLabel><text>{_esc(label)}</text></navLabel>\n"
            f'      <content src="{_esc(fname)}"/>\n'
            f"    </navPoint>"
        )
    if about_xhtml is not None:
        play_order += 1
        ncx_points.append(
            f'    <navPoint id="navPoint-{play_order}" playOrder="{play_order}">\n'
            f"      <navLabel><text>About the Author</text></navLabel>\n"
            f'      <content src="about.xhtml"/>\n'
            f"    </navPoint>"
        )

    toc_ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="urn:uuid:{book_uuid}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        f"  <docTitle><text>{_esc(title_disp)}</text></docTitle>\n"
        "  <navMap>\n"
        + "\n".join(ncx_points)
        + "\n  </navMap>\n"
        "</ncx>\n"
    )

    # OPF manifest and spine
    manifest_lines = [
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="css" href="styles.css" media-type="text/css"/>',
        '    <item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
        '    <item id="copyright" href="copyright.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_lines: list[str] = []

    cover_xhtml: str | None = None
    cover_filename: str | None = None
    if cover_info is not None:
        cover_bytes, cover_ext, cover_mime = cover_info
        cover_filename = f"images/cover{cover_ext}"
        manifest_lines.append(
            f'    <item id="cover-image" href="{_esc(cover_filename)}" media-type="{_esc(cover_mime)}" properties="cover-image"/>'
        )
        manifest_lines.append(
            '    <item id="cover-page" href="cover.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine_lines.append('    <itemref idref="cover-page"/>')
        cover_xhtml = _xhtml_doc(
            "Cover",
            f'  <div class="cover-page"><img src="{_esc(cover_filename)}" alt="Cover"/></div>',
        )

    spine_lines.extend(
        [
            '    <itemref idref="title"/>',
            '    <itemref idref="copyright"/>',
            '    <itemref idref="nav"/>',
        ]
    )

    for item_id, fname, _, _ in chapter_entries:
        manifest_lines.append(
            f'    <item id="{item_id}" href="{_esc(fname)}" media-type="application/xhtml+xml"/>'
        )
        spine_lines.append(f'    <itemref idref="{item_id}"/>')

    if about_xhtml is not None:
        manifest_lines.append(
            '    <item id="about" href="about.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine_lines.append('    <itemref idref="about"/>')

    meta_lines = [
        f'    <dc:identifier id="bookid">urn:uuid:{book_uuid}</dc:identifier>',
        f"    <dc:title>{_esc(title_disp)}</dc:title>",
        f"    <dc:creator>{_esc(author)}</dc:creator>",
        "    <dc:language>en</dc:language>",
        f"    <dc:date>{copyright_year}</dc:date>",
        f'    <meta property="dcterms:modified">{modified_ts}</meta>',
    ]
    if blurb:
        meta_lines.append(f"    <dc:description>{_esc(blurb)}</dc:description>")
    if cover_info is not None:
        meta_lines.append('    <meta name="cover" content="cover-image"/>')

    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="en">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        + "\n".join(meta_lines)
        + "\n  </metadata>\n"
        "  <manifest>\n"
        + "\n".join(manifest_lines)
        + "\n  </manifest>\n"
        '  <spine toc="ncx">\n'
        + "\n".join(spine_lines)
        + "\n  </spine>\n"
        "</package>\n"
    )

    with zipfile.ZipFile(target, "w") as zf:
        # 'mimetype' MUST be first and stored uncompressed (ZIP_STORED) per EPUB spec.
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", _CONTAINER_XML.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/styles.css", _STYLES_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/title.xhtml", title_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/copyright.xhtml", copyright_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        if cover_info is not None and cover_filename is not None and cover_xhtml is not None:
            zf.writestr(f"OEBPS/{cover_filename}", cover_info[0], compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/cover.xhtml", cover_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        for _, fname, _, ch_xhtml in chapter_entries:
            zf.writestr(f"OEBPS/{fname}", ch_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        if about_xhtml is not None:
            zf.writestr("OEBPS/about.xhtml", about_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

    _validate_epub_archive(target)

    return {
        "ok": True,
        "path": str(target),
        "chapters": assembled["chapter_count"],
        "words": assembled["word_count"],
        "bytes": target.stat().st_size,
    }
