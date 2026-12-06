"""Print interior PDF builder for PlotLint (requires optional `plotlint[print]`)."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._text import (
    educate,
    inline_markdown_to_xhtml,
    is_scene_break,
    number_to_words,
    split_blocks,
)
from .assemble import assemble_book

TRIM_SIZES: dict[str, tuple[float, float]] = {
    "5x8": (5.0 * 72.0, 8.0 * 72.0),
    "5.5x8.5": (5.5 * 72.0, 8.5 * 72.0),
    "6x9": (6.0 * 72.0, 9.0 * 72.0),
}

_FONT_CANDIDATES: list[tuple[str, dict[str, list[str]]]] = [
    (
        "Georgia",
        {
            "regular": ["Georgia.ttf"],
            "italic": ["Georgia Italic.ttf", "Georgia_Italic.ttf"],
            "bold": ["Georgia Bold.ttf", "Georgia_Bold.ttf"],
            "bold_italic": ["Georgia Bold Italic.ttf", "Georgia_Bold_Italic.ttf"],
        },
    ),
    (
        "Times New Roman",
        {
            "regular": ["Times New Roman.ttf", "times.ttf"],
            "italic": ["Times New Roman Italic.ttf", "timesi.ttf"],
            "bold": ["Times New Roman Bold.ttf", "timesbd.ttf"],
            "bold_italic": ["Times New Roman Bold Italic.ttf", "timesbi.ttf"],
        },
    ),
    (
        "Liberation Serif",
        {
            "regular": ["LiberationSerif-Regular.ttf"],
            "italic": ["LiberationSerif-Italic.ttf"],
            "bold": ["LiberationSerif-Bold.ttf"],
            "bold_italic": ["LiberationSerif-BoldItalic.ttf"],
        },
    ),
    (
        "DejaVu Serif",
        {
            "regular": ["DejaVuSerif.ttf"],
            "italic": ["DejaVuSerif-Italic.ttf"],
            "bold": ["DejaVuSerif-Bold.ttf"],
            "bold_italic": ["DejaVuSerif-BoldItalic.ttf"],
        },
    ),
    (
        "EB Garamond",
        {
            "regular": ["EBGaramond-Regular.ttf", "EBGaramond12-Regular.ttf"],
            "italic": ["EBGaramond-Italic.ttf", "EBGaramond12-Italic.ttf"],
            "bold": ["EBGaramond-Bold.ttf"],
            "bold_italic": ["EBGaramond-BoldItalic.ttf"],
        },
    ),
    (
        "Crimson Pro",
        {
            "regular": ["CrimsonPro-Regular.ttf"],
            "italic": ["CrimsonPro-Italic.ttf"],
            "bold": ["CrimsonPro-Bold.ttf"],
            "bold_italic": ["CrimsonPro-BoldItalic.ttf"],
        },
    ),
]


def _font_search_dirs() -> list[Path]:
    """Return existing platform font directories across macOS, Linux, and Windows."""
    home = Path.home()
    candidates = [
        Path("/System/Library/Fonts"),
        Path("/System/Library/Fonts/Supplemental"),
        Path("/Library/Fonts"),
        home / "Library" / "Fonts",
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        home / ".local" / "share" / "fonts",
        Path("C:/Windows/Fonts"),
    ]
    return [d for d in candidates if d.is_dir()]


def find_serif_fonts() -> dict[str, str | None]:
    """Discover cross-platform serif TTF font files, or None for ReportLab built-in fallback."""
    dirs = _font_search_dirs()
    file_index: dict[str, str] = {}

    for root_dir in dirs:
        try:
            for dirpath, _, filenames in os.walk(root_dir):
                for fname in filenames:
                    lower = fname.lower()
                    if lower.endswith((".ttf", ".otf")) and fname not in file_index:
                        file_index[fname] = str(Path(dirpath) / fname)
        except OSError:
            continue

    for family, mapping in _FONT_CANDIDATES:
        reg = next((file_index[n] for n in mapping["regular"] if n in file_index), None)
        if reg is not None:
            return {
                "family": family,
                "regular": reg,
                "italic": next((file_index[n] for n in mapping["italic"] if n in file_index), None),
                "bold": next((file_index[n] for n in mapping["bold"] if n in file_index), None),
                "bold_italic": next((file_index[n] for n in mapping["bold_italic"] if n in file_index), None),
            }

    return {
        "family": "Times-Roman",
        "regular": None,
        "italic": None,
        "bold": None,
        "bold_italic": None,
    }


def _hyphenate_text(text: str, hyphenator: Any | None) -> str:
    """Insert soft hyphens when pyphen is available."""
    if hyphenator is None:
        return text
    words = text.split(" ")
    return " ".join(hyphenator.inserted(w, "\u00ad") if len(w) > 6 else w for w in words)


def build_print_pdf(
    book_root: str | Path,
    *,
    out_path: str | Path | None = None,
    trim: str = "5x8",
    source: str = "auto",
) -> dict[str, Any]:
    """Render a paginated trade-paperback print PDF using ReportLab."""
    if trim not in TRIM_SIZES:
        raise ValueError(f"Unsupported trim size '{trim}'. Choose from: {', '.join(sorted(TRIM_SIZES))}.")

    try:
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (
            BaseDocTemplate,
            Frame,
            NextPageTemplate,
            PageBreak,
            PageTemplate,
            Paragraph,
            Spacer,
        )
    except ImportError as exc:
        raise RuntimeError(
            "Print PDF export requires optional dependencies. Install with: pip install plotlint[print]"
        ) from exc

    hyphenator = None
    try:
        import pyphen  # type: ignore[import-not-found]

        hyphenator = pyphen.Pyphen(lang="en_US")
    except Exception:
        hyphenator = None

    context = ctx.load_context(book_root)
    book_dir: Path = context["book_dir"]
    canon: dict[str, Any] = context["canon"]
    scope = canon.get("scope") if isinstance(canon.get("scope"), dict) else {}
    scene_sep = str(scope.get("scene_separator") or "* * *")

    assembled = assemble_book(book_dir, source=source, scene_sep=scene_sep)
    book_id = str(assembled["book_id"])
    title = educate(str(assembled["title"]))
    subtitle = educate(str(assembled.get("subtitle") or ""))
    author = str(assembled.get("author") or "")
    copyright_year = int(assembled["year"])

    target = Path(out_path) if out_path is not None else (book_dir / "exports" / f"{book_id}-{trim}.pdf")
    target.parent.mkdir(parents=True, exist_ok=True)

    # Register fonts if TTF paths are available; otherwise fall back to Times-Roman.
    fonts = find_serif_fonts()
    regular_font = "Times-Roman"
    italic_font = "Times-Italic"
    bold_font = "Times-Bold"
    bold_italic_font = "Times-BoldItalic"

    reg_path = fonts.get("regular")
    if reg_path and reg_path.lower().endswith(".ttf"):
        try:
            pdfmetrics.registerFont(TTFont("PlotLintSerif", reg_path))
            regular_font = "PlotLintSerif"
            it_path = fonts.get("italic")
            bd_path = fonts.get("bold")
            bi_path = fonts.get("bold_italic")
            if it_path and it_path.lower().endswith(".ttf"):
                pdfmetrics.registerFont(TTFont("PlotLintSerif-Italic", it_path))
                italic_font = "PlotLintSerif-Italic"
            else:
                italic_font = regular_font
            if bd_path and bd_path.lower().endswith(".ttf"):
                pdfmetrics.registerFont(TTFont("PlotLintSerif-Bold", bd_path))
                bold_font = "PlotLintSerif-Bold"
            else:
                bold_font = regular_font
            if bi_path and bi_path.lower().endswith(".ttf"):
                pdfmetrics.registerFont(TTFont("PlotLintSerif-BoldItalic", bi_path))
                bold_italic_font = "PlotLintSerif-BoldItalic"
            else:
                bold_italic_font = bold_font
            pdfmetrics.registerFontFamily(
                "PlotLintSerif",
                normal=regular_font,
                bold=bold_font,
                italic=italic_font,
                boldItalic=bold_italic_font,
            )
        except Exception:
            regular_font = "Times-Roman"
            italic_font = "Times-Italic"
            bold_font = "Times-Bold"
            bold_italic_font = "Times-BoldItalic"

    page_w, page_h = TRIM_SIZES[trim]
    margin_top = 0.75 * inch
    margin_bottom = 0.75 * inch
    margin_gutter = 0.75 * inch
    margin_outer = 0.625 * inch

    def _draw_running(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont(regular_font, 8.5)
        page_num = canvas.getPageNumber()
        y_header = page_h - 0.45 * inch
        y_footer = 0.45 * inch
        if page_num % 2 == 0:
            canvas.drawCentredString(page_w / 2.0, y_header, author.upper() if author else title.upper())
        else:
            canvas.drawCentredString(page_w / 2.0, y_header, title.upper())
        canvas.drawCentredString(page_w / 2.0, y_footer, str(page_num))
        canvas.restoreState()

    def _draw_frontmatter(canvas: Any, doc: Any) -> None:
        return None

    frame = Frame(
        margin_gutter,
        margin_bottom,
        page_w - margin_gutter - margin_outer,
        page_h - margin_top - margin_bottom,
        id="body",
    )

    doc = BaseDocTemplate(
        str(target),
        pagesize=(page_w, page_h),
        title=str(assembled["title"]),
        author=author,
    )
    doc.addPageTemplates(
        [
            PageTemplate(id="front", frames=[frame], onPage=_draw_frontmatter),
            PageTemplate(id="body", frames=[frame], onPage=_draw_running),
        ]
    )

    style_title = ParagraphStyle(
        "BookTitle",
        fontName=bold_font,
        fontSize=22,
        leading=28,
        alignment=TA_CENTER,
        spaceAfter=10,
    )
    style_subtitle = ParagraphStyle(
        "BookSubtitle",
        fontName=italic_font,
        fontSize=12,
        leading=16,
        alignment=TA_CENTER,
        spaceAfter=24,
    )
    style_author = ParagraphStyle(
        "BookAuthor",
        fontName=regular_font,
        fontSize=13,
        leading=18,
        alignment=TA_CENTER,
    )
    style_copyright = ParagraphStyle(
        "Copyright",
        fontName=regular_font,
        fontSize=9.5,
        leading=14,
        alignment=TA_LEFT,
        spaceAfter=6,
    )
    style_ch_num = ParagraphStyle(
        "ChapterNum",
        fontName=regular_font,
        fontSize=10,
        leading=14,
        alignment=TA_CENTER,
        spaceAfter=6,
    )
    style_ch_title = ParagraphStyle(
        "ChapterTitle",
        fontName=bold_font,
        fontSize=16,
        leading=21,
        alignment=TA_CENTER,
        spaceAfter=22,
    )
    style_body = ParagraphStyle(
        "BodyIndent",
        fontName=regular_font,
        fontSize=10.5,
        leading=14.5,
        alignment=TA_JUSTIFY,
        firstLineIndent=16,
        spaceAfter=0,
    )
    style_body_first = ParagraphStyle(
        "BodyFirst",
        parent=style_body,
        firstLineIndent=0,
    )
    style_scene_break = ParagraphStyle(
        "SceneBreak",
        fontName=regular_font,
        fontSize=10.5,
        leading=14.5,
        alignment=TA_CENTER,
        spaceBefore=10,
        spaceAfter=10,
    )

    story: list[Any] = [
        Spacer(1, page_h * 0.24),
        Paragraph(html.escape(title), style_title),
    ]
    if subtitle:
        story.append(Paragraph(html.escape(subtitle), style_subtitle))
    if author:
        story.append(Spacer(1, 24))
        story.append(Paragraph(html.escape(author), style_author))

    story.append(PageBreak())
    story.append(Spacer(1, page_h * 0.55))
    story.append(Paragraph(html.escape(title), style_copyright))
    story.append(
        Paragraph(
            html.escape(f"Copyright © {copyright_year} {author}".strip()),
            style_copyright,
        )
    )
    story.append(Paragraph("All rights reserved.", style_copyright))
    story.append(NextPageTemplate("body"))

    for ch in assembled["chapters"]:
        story.append(PageBreak())
        story.append(Spacer(1, 0.5 * inch))
        ch_word = number_to_words(int(ch["number"]))
        story.append(Paragraph(f"CHAPTER {ch_word}", style_ch_num))
        ch_title = educate(str(ch.get("title") or ""))
        if ch_title:
            story.append(Paragraph(html.escape(ch_title), style_ch_title))

        first_para = True
        for block in split_blocks(ch["markdown"]):
            if is_scene_break(block, scene_sep):
                story.append(Paragraph(html.escape(scene_sep.strip() or "* * *"), style_scene_break))
                first_para = True
                continue
            markup = inline_markdown_to_xhtml(block, smart_quotes=True)
            markup = markup.replace("<strong>", "<b>").replace("</strong>", "</b>")
            markup = markup.replace("<em>", "<i>").replace("</em>", "</i>")
            markup = _hyphenate_text(markup, hyphenator)
            story.append(Paragraph(markup, style_body_first if first_para else style_body))
            first_para = False

    doc.build(story)

    return {
        "ok": True,
        "path": str(target),
        "trim": trim,
        "chapters": assembled["chapter_count"],
        "words": assembled["word_count"],
        "bytes": target.stat().st_size,
    }
