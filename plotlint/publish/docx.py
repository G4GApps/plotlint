"""Pure-stdlib OOXML (.docx) standard manuscript exporter for PlotLint."""

from __future__ import annotations

import datetime
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._text import (
    educate,
    is_scene_break,
    number_to_words,
    split_blocks,
)
from .assemble import assemble_book

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_DCTERMS_NS = "http://purl.org/dc/terms/"
_XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
_APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"

for _prefix, _uri in (
    ("w", _W_NS),
    ("r", _R_NS),
    ("cp", _CP_NS),
    ("dc", _DC_NS),
    ("dcterms", _DCTERMS_NS),
    ("xsi", _XSI_NS),
):
    ET.register_namespace(_prefix, _uri)

_INLINE_TOKEN_RE = re.compile(
    r"(\*\*\*(?!\s)(.+?)(?<!\s)\*\*\*"
    r"|\*\*(?!\s)(.+?)(?<!\s)\*\*"
    r"|(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)"
    r"|(?<!\w)_(?!\s)([^_\n]+?)(?<!\s)_(?!\w))"
)


def _w(tag: str) -> str:
    return f"{{{_W_NS}}}{tag}"


def _w_attr(name: str) -> str:
    return f"{{{_W_NS}}}{name}"


def _to_xml_bytes(elem: ET.Element) -> bytes:
    return ET.tostring(elem, encoding="utf-8", xml_declaration=True) + b"\n"


def _parse_inline_runs(
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
) -> list[tuple[str, bool, bool]]:
    """Split inline markdown (*italic*, **bold**, ***both***) into styled text runs."""
    if not text:
        return []
    runs: list[tuple[str, bool, bool]] = []
    pos = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            runs.append((text[pos:start], bold, italic))
        if match.group(2) is not None:
            runs.extend(_parse_inline_runs(match.group(2), bold=True, italic=True))
        elif match.group(3) is not None:
            runs.extend(_parse_inline_runs(match.group(3), bold=True, italic=italic))
        elif match.group(4) is not None:
            runs.extend(_parse_inline_runs(match.group(4), bold=bold, italic=True))
        elif match.group(5) is not None:
            runs.extend(_parse_inline_runs(match.group(5), bold=bold, italic=True))
        pos = end
    if pos < len(text):
        runs.append((text[pos:], bold, italic))
    return runs


def _append_run(
    p_elem: ET.Element,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    sz: int | None = None,
) -> ET.Element:
    r = ET.SubElement(p_elem, _w("r"))
    if bold or italic or sz is not None:
        rpr = ET.SubElement(r, _w("rPr"))
        if bold:
            ET.SubElement(rpr, _w("b"))
        if italic:
            ET.SubElement(rpr, _w("i"))
        if sz is not None:
            ET.SubElement(rpr, _w("sz"), {_w_attr("val"): str(sz)})
            ET.SubElement(rpr, _w("szCs"), {_w_attr("val"): str(sz)})
    t = ET.SubElement(r, _w("t"))
    if text[:1].isspace() or text[-1:].isspace() or "  " in text:
        t.set(f"{{{_XML_NS}}}space", "preserve")
    t.text = text
    return r


def _append_paragraph(
    body: ET.Element,
    runs: list[tuple[str, bool, bool]],
    *,
    style: str | None = None,
    align: str | None = None,
    first_line: int | None = None,
    left_indent: int | None = None,
    right_indent: int | None = None,
    line: int = 480,
    line_rule: str = "auto",
    space_before: int = 0,
    space_after: int = 0,
    sz: int | None = None,
) -> ET.Element:
    p = ET.SubElement(body, _w("p"))
    ppr = ET.SubElement(p, _w("pPr"))
    if style:
        ET.SubElement(ppr, _w("pStyle"), {_w_attr("val"): style})
    if align:
        ET.SubElement(ppr, _w("jc"), {_w_attr("val"): align})
    ET.SubElement(
        ppr,
        _w("spacing"),
        {
            _w_attr("before"): str(space_before),
            _w_attr("after"): str(space_after),
            _w_attr("line"): str(line),
            _w_attr("lineRule"): line_rule,
        },
    )
    if first_line is not None or left_indent is not None or right_indent is not None:
        ind_attrs: dict[str, str] = {}
        if left_indent is not None:
            ind_attrs[_w_attr("left")] = str(left_indent)
        if right_indent is not None:
            ind_attrs[_w_attr("right")] = str(right_indent)
        if first_line is not None:
            ind_attrs[_w_attr("firstLine")] = str(first_line)
        ET.SubElement(ppr, _w("ind"), ind_attrs)

    for chunk, is_bold, is_italic in runs:
        if chunk:
            _append_run(p, chunk, bold=is_bold, italic=is_italic, sz=sz)
    return p


def _append_page_break(body: ET.Element) -> None:
    p = ET.SubElement(body, _w("p"))
    r = ET.SubElement(p, _w("r"))
    ET.SubElement(r, _w("br"), {_w_attr("type"): "page"})


def _build_content_types() -> bytes:
    root = ET.Element("Types", {"xmlns": _CT_NS})
    ET.SubElement(
        root,
        "Default",
        {
            "Extension": "rels",
            "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
        },
    )
    ET.SubElement(
        root,
        "Default",
        {"Extension": "xml", "ContentType": "application/xml"},
    )
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/word/document.xml",
            "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        },
    )
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/word/styles.xml",
            "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml",
        },
    )
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/docProps/core.xml",
            "ContentType": "application/vnd.openxmlformats-package.core-properties+xml",
        },
    )
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/docProps/app.xml",
            "ContentType": "application/vnd.openxmlformats-officedocument.extended-properties+xml",
        },
    )
    return _to_xml_bytes(root)


def _build_root_rels() -> bytes:
    root = ET.Element("Relationships", {"xmlns": _PKG_REL_NS})
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId1",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
            "Target": "word/document.xml",
        },
    )
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId2",
            "Type": "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
            "Target": "docProps/core.xml",
        },
    )
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId3",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties",
            "Target": "docProps/app.xml",
        },
    )
    return _to_xml_bytes(root)


def _build_document_rels() -> bytes:
    root = ET.Element("Relationships", {"xmlns": _PKG_REL_NS})
    ET.SubElement(
        root,
        "Relationship",
        {
            "Id": "rId1",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
            "Target": "styles.xml",
        },
    )
    return _to_xml_bytes(root)


def _build_core_props(title: str, author: str, timestamp: str) -> bytes:
    root = ET.Element(f"{{{_CP_NS}}}coreProperties")
    dc_title = ET.SubElement(root, f"{{{_DC_NS}}}title")
    dc_title.text = title
    dc_creator = ET.SubElement(root, f"{{{_DC_NS}}}creator")
    dc_creator.text = author
    created = ET.SubElement(
        root,
        f"{{{_DCTERMS_NS}}}created",
        {f"{{{_XSI_NS}}}type": "dcterms:W3CDTF"},
    )
    created.text = timestamp
    modified = ET.SubElement(
        root,
        f"{{{_DCTERMS_NS}}}modified",
        {f"{{{_XSI_NS}}}type": "dcterms:W3CDTF"},
    )
    modified.text = timestamp
    return _to_xml_bytes(root)


def _build_app_props(word_count: int) -> bytes:
    root = ET.Element("Properties", {"xmlns": _APP_NS})
    app = ET.SubElement(root, "Application")
    app.text = "PlotLint"
    words = ET.SubElement(root, "Words")
    words.text = str(word_count)
    return _to_xml_bytes(root)


def _build_styles_xml() -> bytes:
    styles = ET.Element(_w("styles"))

    doc_defaults = ET.SubElement(styles, _w("docDefaults"))
    rpr_def = ET.SubElement(doc_defaults, _w("rPrDefault"))
    rpr = ET.SubElement(rpr_def, _w("rPr"))
    ET.SubElement(
        rpr,
        _w("rFonts"),
        {
            _w_attr("ascii"): "Times New Roman",
            _w_attr("hAnsi"): "Times New Roman",
            _w_attr("cs"): "Times New Roman",
            _w_attr("eastAsia"): "Times New Roman",
        },
    )
    ET.SubElement(rpr, _w("sz"), {_w_attr("val"): "24"})
    ET.SubElement(rpr, _w("szCs"), {_w_attr("val"): "24"})

    ppr_def = ET.SubElement(doc_defaults, _w("pPrDefault"))
    ppr = ET.SubElement(ppr_def, _w("pPr"))
    ET.SubElement(
        ppr,
        _w("spacing"),
        {
            _w_attr("before"): "0",
            _w_attr("after"): "0",
            _w_attr("line"): "480",
            _w_attr("lineRule"): "auto",
        },
    )

    def add_style(
        style_id: str,
        name: str,
        *,
        default: bool = False,
        based_on: str | None = "Normal",
        align: str | None = None,
        first_line: int | None = None,
        bold: bool = False,
        italic: bool = False,
        sz: int = 24,
    ) -> None:
        attrs: dict[str, str] = {
            _w_attr("type"): "paragraph",
            _w_attr("styleId"): style_id,
        }
        if default:
            attrs[_w_attr("default")] = "1"
        st = ET.SubElement(styles, _w("style"), attrs)
        ET.SubElement(st, _w("name"), {_w_attr("val"): name})
        if based_on and style_id != "Normal":
            ET.SubElement(st, _w("basedOn"), {_w_attr("val"): based_on})
        ET.SubElement(st, _w("qFormat"))

        sppr = ET.SubElement(st, _w("pPr"))
        if align:
            ET.SubElement(sppr, _w("jc"), {_w_attr("val"): align})
        ET.SubElement(
            sppr,
            _w("spacing"),
            {
                _w_attr("before"): "0",
                _w_attr("after"): "0",
                _w_attr("line"): "480",
                _w_attr("lineRule"): "auto",
            },
        )
        if first_line is not None:
            ET.SubElement(sppr, _w("ind"), {_w_attr("firstLine"): str(first_line)})

        srpr = ET.SubElement(st, _w("rPr"))
        ET.SubElement(
            srpr,
            _w("rFonts"),
            {
                _w_attr("ascii"): "Times New Roman",
                _w_attr("hAnsi"): "Times New Roman",
                _w_attr("cs"): "Times New Roman",
                _w_attr("eastAsia"): "Times New Roman",
            },
        )
        if bold:
            ET.SubElement(srpr, _w("b"))
        if italic:
            ET.SubElement(srpr, _w("i"))
        ET.SubElement(srpr, _w("sz"), {_w_attr("val"): str(sz)})
        ET.SubElement(srpr, _w("szCs"), {_w_attr("val"): str(sz)})

    add_style("Normal", "Normal", default=True, based_on=None, align="left", first_line=720)
    add_style("FirstParagraph", "First Paragraph", align="left", first_line=0)
    add_style("Title", "Title", align="center", first_line=0, bold=True, sz=28)
    add_style("Subtitle", "Subtitle", align="center", first_line=0, italic=True, sz=24)
    add_style("ChapterHeading", "Chapter Heading", align="center", first_line=0, bold=True, sz=24)
    add_style("SceneBreak", "Scene Break", align="center", first_line=0, sz=24)

    return _to_xml_bytes(styles)


def _build_document_xml(
    assembled: dict[str, Any],
    *,
    scene_sep: str,
    smart_quotes: bool,
    copyright_year: int,
) -> bytes:
    document = ET.Element(_w("document"))
    body = ET.SubElement(document, _w("body"))

    title = str(assembled["title"])
    subtitle = str(assembled.get("subtitle") or "").strip()
    series = str(assembled.get("series") or "").strip()
    number = assembled.get("number")
    author = str(assembled.get("author") or "Unknown Author")
    word_count = int(assembled.get("word_count") or 0)

    def fmt(text: str) -> str:
        return educate(text) if smart_quotes else text

    # Standard manuscript title page
    _append_paragraph(
        body,
        [(f"Approx. {word_count:,} words", False, False)],
        style="FirstParagraph",
        align="right",
        first_line=0,
    )
    for _ in range(4):
        _append_paragraph(body, [("", False, False)], style="FirstParagraph", align="center", first_line=0)

    if series:
        badge = f"{series}, Book {number}" if number is not None else series
        _append_paragraph(
            body,
            [(fmt(badge), False, False)],
            style="FirstParagraph",
            align="center",
            first_line=0,
        )

    _append_paragraph(
        body,
        [(fmt(title).upper(), True, False)],
        style="Title",
        align="center",
        first_line=0,
        sz=28,
    )

    if subtitle:
        _append_paragraph(
            body,
            [(fmt(subtitle), False, True)],
            style="Subtitle",
            align="center",
            first_line=0,
        )

    _append_paragraph(
        body,
        [(f"by {fmt(author)}", False, False)],
        style="FirstParagraph",
        align="center",
        first_line=0,
    )
    _append_paragraph(
        body,
        [(f"Copyright © {copyright_year} {author}", False, False)],
        style="FirstParagraph",
        align="center",
        first_line=0,
    )

    chapters = assembled.get("chapters") or []
    for idx, ch in enumerate(chapters):
        _append_page_break(body)

        ch_num = int(ch["number"])
        ch_word = number_to_words(ch_num)
        _append_paragraph(
            body,
            [(f"CHAPTER {ch_word}", True, False)],
            style="ChapterHeading",
            align="center",
            first_line=0,
        )

        ch_title = str(ch.get("title") or "").strip()
        if ch_title:
            _append_paragraph(
                body,
                [(fmt(ch_title), False, False)],
                style="ChapterHeading",
                align="center",
                first_line=0,
            )

        _append_paragraph(body, [("", False, False)], style="FirstParagraph", align="left", first_line=0)

        first_para = True
        for block in split_blocks(ch["markdown"]):
            if is_scene_break(block, scene_sep):
                sep_disp = scene_sep.strip() or "* * *"
                _append_paragraph(
                    body,
                    [(sep_disp, False, False)],
                    style="SceneBreak",
                    align="center",
                    first_line=0,
                )
                first_para = True
                continue

            if block.startswith("#"):
                heading_text = " ".join(line.strip() for line in block.lstrip("#").strip().splitlines())
                heading_disp = fmt(heading_text)
                runs = _parse_inline_runs(heading_disp, bold=True)
                _append_paragraph(
                    body,
                    runs,
                    style="ChapterHeading",
                    align="center",
                    first_line=0,
                )
                first_para = True
                continue

            if block.lstrip().startswith(">"):
                quote_lines = [ln.lstrip()[1:].strip() for ln in block.splitlines()]
                quote_text = fmt(" ".join(quote_lines))
                runs = _parse_inline_runs(quote_text, italic=True)
                _append_paragraph(
                    body,
                    runs,
                    style="FirstParagraph",
                    align="left",
                    first_line=0,
                    left_indent=720,
                    right_indent=720,
                )
                first_para = True
                continue

            flat = " ".join(line.strip() for line in block.splitlines())
            para_text = fmt(flat)
            runs = _parse_inline_runs(para_text)
            if first_para:
                _append_paragraph(
                    body,
                    runs,
                    style="FirstParagraph",
                    align="left",
                    first_line=0,
                )
                first_para = False
            else:
                _append_paragraph(
                    body,
                    runs,
                    style="Normal",
                    align="left",
                    first_line=720,
                )

    # US Letter 8.5 x 11 in (12240 x 15840 twips) with 1-inch (1440 twips) margins
    sect_pr = ET.SubElement(body, _w("sectPr"))
    ET.SubElement(
        sect_pr,
        _w("pgSz"),
        {_w_attr("w"): "12240", _w_attr("h"): "15840"},
    )
    ET.SubElement(
        sect_pr,
        _w("pgMar"),
        {
            _w_attr("top"): "1440",
            _w_attr("right"): "1440",
            _w_attr("bottom"): "1440",
            _w_attr("left"): "1440",
            _w_attr("header"): "720",
            _w_attr("footer"): "720",
            _w_attr("gutter"): "0",
        },
    )

    return _to_xml_bytes(document)


def _validate_docx_archive(docx_path: Path) -> None:
    """Verify OOXML ZIP entries and XML well-formedness."""
    with zipfile.ZipFile(docx_path, "r") as zf:
        names = set(zf.namelist())
        for required in (
            "[Content_Types].xml",
            "_rels/.rels",
            "word/_rels/document.xml.rels",
            "word/document.xml",
            "word/styles.xml",
        ):
            if required not in names:
                raise RuntimeError(f"Invalid DOCX: missing required entry '{required}'.")

        for name in names:
            if name.endswith((".xml", ".rels")):
                ET.fromstring(zf.read(name))


def build_docx(
    book_root: str | Path,
    *,
    out_path: str | Path | None = None,
    source: str = "auto",
    smart_quotes: bool = True,
    year: int | None = None,
) -> dict[str, Any]:
    """Build a standard-manuscript OOXML (.docx) archive from a PlotLint book and validate it."""
    context = ctx.load_context(book_root)
    book_dir: Path = context["book_dir"]
    canon: dict[str, Any] = context["canon"]
    scope = canon.get("scope") if isinstance(canon.get("scope"), dict) else {}
    scene_sep = str(scope.get("scene_separator") or "* * *")

    assembled = assemble_book(book_dir, source=source, scene_sep=scene_sep)
    book_id = str(assembled["book_id"])
    title = str(assembled["title"])
    author = str(assembled.get("author") or "Unknown Author")
    copyright_year = int(year if year is not None else assembled["year"])

    target = Path(out_path) if out_path is not None else (book_dir / "exports" / f"{book_id}.docx")
    target.parent.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _build_content_types())
        zf.writestr("_rels/.rels", _build_root_rels())
        zf.writestr("word/_rels/document.xml.rels", _build_document_rels())
        zf.writestr("docProps/core.xml", _build_core_props(title, author, timestamp))
        zf.writestr("docProps/app.xml", _build_app_props(int(assembled["word_count"])))
        zf.writestr("word/styles.xml", _build_styles_xml())
        zf.writestr(
            "word/document.xml",
            _build_document_xml(
                assembled,
                scene_sep=scene_sep,
                smart_quotes=smart_quotes,
                copyright_year=copyright_year,
            ),
        )

    _validate_docx_archive(target)

    return {
        "ok": True,
        "path": str(target),
        "chapters": assembled["chapter_count"],
        "words": assembled["word_count"],
        "bytes": target.stat().st_size,
    }
