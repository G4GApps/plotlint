"""Shared pure-stdlib prose helpers for plotlint.prose."""

from __future__ import annotations

import re
from pathlib import Path

from .. import context as ctx

_QUOTED_RE = re.compile(r"[“\"][^”\"]*[”\"]")
_SCENE_SEP_RE = re.compile(r"^[ \t]*(?:\*\s*\*\s*\*|---)[ \t]*$")
_FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?\r?\n)?---[ \t]*(?:\r?\n|$)", re.DOTALL)


def strip_frontmatter(text: str) -> tuple[str, int]:
    """Remove a leading YAML frontmatter block and return (stripped_text, line_offset)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return text, 0
    prefix = m.group(0)
    line_offset = prefix.count("\n")
    return text[m.end():], line_offset


def strip_dialogue(text: str) -> str:
    """Replace quoted dialogue spans with a single space."""
    return _QUOTED_RE.sub(" ", text)


def mask_dialogue(text: str) -> str:
    """Replace quoted dialogue with spaces while preserving character offsets and newlines."""
    return _QUOTED_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def is_structural_line(line: str) -> bool:
    """Return True for blank lines, markdown headings, scene breaks, and italic record blocks."""
    s = line.strip()
    if not s:
        return True
    if s.startswith("#") or _SCENE_SEP_RE.match(s):
        return True
    return s.startswith("*") and s.endswith("*") and s.count("*") >= 2 and not s.startswith("**")


def split_sentences(text: str) -> list[str]:
    """Split prose text into trimmed non-empty sentences."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def split_paragraphs(text: str) -> list[tuple[int, str]]:
    """Return [(1_based_start_line, block_text)] for non-empty blank-line-delimited blocks."""
    blocks: list[tuple[int, str]] = []
    cur: list[str] = []
    start: int | None = None
    for idx, line in enumerate(text.splitlines(), 1):
        if line.strip():
            if start is None:
                start = idx
            cur.append(line)
        else:
            if cur and start is not None:
                blocks.append((start, "\n".join(cur)))
            cur = []
            start = None
    if cur and start is not None:
        blocks.append((start, "\n".join(cur)))
    return blocks


def resolve_prose_files(
    paths_or_book: str | Path | list[Path] | list[str] | tuple[Path | str, ...],
    folder: str = "working-copy",
) -> tuple[list[Path], Path | None]:
    """Resolve a book root, directory, file, or path list into (files, book_root_or_none)."""
    if isinstance(paths_or_book, (list, tuple)):
        files = [Path(p) for p in paths_or_book]
        book_root = ctx.find_book_root(files[0]) if files else None
        return files, book_root

    target = Path(paths_or_book)
    if target.is_file():
        return [target], ctx.find_book_root(target)

    if target.is_dir():
        book_root = ctx.find_book_root(target)
        if book_root is not None and target.resolve() == book_root.resolve():
            files = ctx.scene_files(book_root, folder=folder)
            if files:
                return files, book_root
        if (target / folder).is_dir():
            files = sorted((target / folder).glob("*.md"))
            if files:
                return files, book_root
        files = sorted(target.glob("S[0-9][0-9]*-*.md"))
        if not files:
            files = sorted(target.glob("*.md"))
        return files, book_root

    # Allow book slug resolution via context.resolve_book when target is not an existing path.
    try:
        book_root = ctx.resolve_book(paths_or_book)
        return ctx.scene_files(book_root, folder=folder), book_root
    except ctx.BookContextError:
        return [], None


def scene_label(path: Path) -> str:
    """Return concise display label for a scene or chapter file."""
    return path.name
