"""Plain-text (.txt) manuscript/ebook formatter for PlotLint."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import context as ctx
from ._text import (
    educate,
    inline_markdown_to_txt,
    is_scene_break,
    number_to_words,
    split_blocks,
)
from .assemble import assemble_book


def _render_txt(
    assembled: dict[str, Any],
    *,
    scene_sep: str,
    smart_quotes: bool,
    copyright_year: int,
) -> str:
    """Render an assembled book dictionary into clean formatted plain text."""
    lines: list[str] = []

    title = str(assembled["title"])
    subtitle = str(assembled.get("subtitle") or "")
    series = str(assembled.get("series") or "")
    number = assembled.get("number")
    author = str(assembled.get("author") or "")

    title_out = educate(title) if smart_quotes else title
    lines.append(title_out.upper())

    if series:
        badge = f"{series}, Book {number}" if number is not None else series
        lines.append(educate(badge) if smart_quotes else badge)
    elif subtitle:
        lines.append(educate(subtitle) if smart_quotes else subtitle)

    if author:
        byline = f"by {author}"
        lines.append(educate(byline) if smart_quotes else byline)

    lines.append("")
    if author:
        lines.append(f"Copyright © {copyright_year} {author}")
    else:
        lines.append(f"Copyright © {copyright_year}")
    lines.append("All rights reserved.")

    chapter_sep = "\n\n\n\n"
    rendered_chapters: list[str] = []

    for ch in assembled["chapters"]:
        ch_lines: list[str] = []
        ch_word = number_to_words(int(ch["number"]))
        ch_lines.append(f"CHAPTER {ch_word}")
        ch_title = str(ch.get("title") or "").strip()
        if ch_title:
            ch_lines.append(educate(ch_title) if smart_quotes else ch_title)
        ch_lines.append("")

        blocks = split_blocks(ch["markdown"])
        body_parts: list[str] = []
        for block in blocks:
            if is_scene_break(block, scene_sep):
                txt_sep = "*  *  *" if scene_sep.strip() == "* * *" else scene_sep.strip()
                body_parts.append(txt_sep)
                continue
            if block.startswith("#"):
                heading_text = block.lstrip("#").strip()
                body_parts.append(inline_markdown_to_txt(heading_text, smart_quotes=smart_quotes))
                continue
            body_parts.append(inline_markdown_to_txt(block, smart_quotes=smart_quotes))

        ch_lines.append("\n\n".join(body_parts))
        rendered_chapters.append("\n".join(ch_lines))

    header_block = "\n".join(lines)
    if rendered_chapters:
        return header_block + chapter_sep + chapter_sep.join(rendered_chapters) + "\n"
    return header_block + "\n"


def build_txt(
    book_root: str | Path,
    *,
    out_path: str | Path | None = None,
    source: str = "auto",
    smart_quotes: bool = True,
    verify: bool = False,
    year: int | None = None,
) -> dict[str, Any]:
    """Build a formatted plain-text manuscript export for a PlotLint book."""
    context = ctx.load_context(book_root)
    book_dir: Path = context["book_dir"]
    canon: dict[str, Any] = context["canon"]
    scope = canon.get("scope") if isinstance(canon.get("scope"), dict) else {}
    scene_sep = str(scope.get("scene_separator") or "* * *")

    assembled = assemble_book(book_dir, source=source, scene_sep=scene_sep)
    copyright_year = int(year if year is not None else assembled["year"])

    target = Path(out_path) if out_path is not None else (book_dir / "exports" / f"{assembled['book_id']}.txt")

    rendered = _render_txt(
        assembled,
        scene_sep=scene_sep,
        smart_quotes=smart_quotes,
        copyright_year=copyright_year,
    )

    matches_existing = False
    if target.is_file():
        matches_existing = target.read_text(encoding="utf-8") == rendered

    if verify:
        size = target.stat().st_size if target.is_file() else 0
        return {
            "ok": matches_existing,
            "path": str(target),
            "chapters": assembled["chapter_count"],
            "words": assembled["word_count"],
            "bytes": size,
            "matches_existing": matches_existing,
            "verified": True,
        }

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rendered, encoding="utf-8")

    return {
        "ok": True,
        "path": str(target),
        "chapters": assembled["chapter_count"],
        "words": assembled["word_count"],
        "bytes": target.stat().st_size,
        "matches_existing": matches_existing,
    }
