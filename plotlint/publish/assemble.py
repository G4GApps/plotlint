"""Manuscript assembly from Story Plan chapters and scene markdown files."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._text import strip_leading_comment

_VALID_SOURCES = {"auto", "manuscript", "working-copy"}


def _find_scene_file(folder_dir: Path, scene_id: str) -> Path | None:
    """Locate SNN-*.md (or fallback SNN.md) inside a scene folder."""
    if not folder_dir.is_dir():
        return None
    matches = sorted(folder_dir.glob(f"{scene_id}-*.md"))
    if matches:
        return matches[0]
    exact = folder_dir / f"{scene_id}.md"
    if exact.is_file():
        return exact
    return None


def _resolve_scene_path(book_dir: Path, scene_id: str, source: str) -> Path:
    """Resolve the markdown file path for a scene ID according to source mode."""
    ms_dir = book_dir / "manuscript"
    wc_dir = book_dir / "working-copy"

    if source == "manuscript":
        found = _find_scene_file(ms_dir, scene_id)
        if found is None:
            raise FileNotFoundError(
                f"Missing manuscript scene '{scene_id}' in {ms_dir}"
            )
        return found

    if source == "working-copy":
        found = _find_scene_file(wc_dir, scene_id)
        if found is None:
            raise FileNotFoundError(
                f"Missing working-copy scene '{scene_id}' in {wc_dir}"
            )
        return found

    # source == "auto"
    found = _find_scene_file(ms_dir, scene_id) or _find_scene_file(wc_dir, scene_id)
    if found is None:
        raise FileNotFoundError(
            f"Missing scene '{scene_id}' in both {ms_dir} and {wc_dir}"
        )
    return found


def assemble_book(
    book_root: str | Path,
    *,
    source: str = "auto",
    scene_sep: str | None = None,
) -> dict[str, Any]:
    """Assemble chapters and scenes of a PlotLint book into structured manuscript data."""
    if source not in _VALID_SOURCES:
        raise ValueError(
            f"Invalid source '{source}'. Expected one of: {', '.join(sorted(_VALID_SOURCES))}."
        )

    context = ctx.load_context(book_root)
    book_dir: Path = context["book_dir"]
    book_meta: dict[str, Any] = context["book"]
    series_meta: dict[str, Any] = context["series"]
    author_meta: dict[str, Any] = context["author"]
    plan: dict[str, Any] = context["plan"]
    canon: dict[str, Any] = context["canon"]

    resolved_sep = scene_sep
    if resolved_sep is None:
        scope = canon.get("scope") if isinstance(canon.get("scope"), dict) else {}
        resolved_sep = str(scope.get("scene_separator") or "* * *")

    raw_chapters = plan.get("chapters") if isinstance(plan.get("chapters"), list) else []
    if not raw_chapters and isinstance(plan.get("scenes"), list) and plan["scenes"]:
        raw_chapters = [
            {
                "number": idx,
                "title": str(sc.get("title") or f"Chapter {idx}"),
                "scenes": [sc["id"]],
            }
            for idx, sc in enumerate(plan["scenes"], start=1)
            if isinstance(sc, dict) and sc.get("id")
        ]

    chapters: list[dict[str, Any]] = []
    total_scenes = 0
    total_words = 0

    for idx, ch in enumerate(raw_chapters, start=1):
        if not isinstance(ch, dict):
            continue
        ch_num = int(ch.get("number") or idx)
        ch_title = str(ch.get("title") or f"Chapter {ch_num}")
        scene_ids = [str(sid) for sid in (ch.get("scenes") or []) if sid]

        scene_texts: list[str] = []
        for sid in scene_ids:
            scene_path = _resolve_scene_path(book_dir, sid, source)
            raw_text = scene_path.read_text(encoding="utf-8")
            cleaned = strip_leading_comment(raw_text)
            scene_texts.append(cleaned)

        chapter_md = f"\n\n{resolved_sep}\n\n".join(scene_texts)
        ch_words = sum(len(s.split()) for s in scene_texts)

        total_scenes += len(scene_texts)
        total_words += ch_words

        chapters.append(
            {
                "number": ch_num,
                "title": ch_title,
                "scenes": scene_texts,
                "markdown": chapter_md,
                "word_count": ch_words,
            }
        )

    year_val = book_meta.get("year")
    if year_val is None:
        year_val = datetime.date.today().year

    return {
        "book_id": book_meta.get("book_id") or plan.get("book_id") or book_dir.name,
        "title": book_meta.get("title") or plan.get("title") or book_dir.name,
        "subtitle": book_meta.get("subtitle") or "",
        "author": author_meta.get("name") or "",
        "series": series_meta.get("title") or book_meta.get("series_slug") or "",
        "number": book_meta.get("number"),
        "year": int(year_val),
        "word_count": total_words,
        "scene_count": total_scenes,
        "chapter_count": len(chapters),
        "chapters": chapters,
    }
