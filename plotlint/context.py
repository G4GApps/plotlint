"""Workspace, genre pack, style pack, and law chain resolution for PlotLint."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent
DATA_DIR = PACKAGE_ROOT / "data"
GENRES_DIR = DATA_DIR / "genres"
STYLE_PACKS_DIR = DATA_DIR / "style-packs"
NAMES_CORPUS_PATH = DATA_DIR / "names" / "corpus.csv"
_PKG_SCHEMAS_DIR = PACKAGE_ROOT / "schemas"
SCHEMAS_DIR = _PKG_SCHEMAS_DIR if _PKG_SCHEMAS_DIR.is_dir() else (PACKAGE_ROOT.parent / "schemas")


class BookContextError(RuntimeError):
    """Raised when a workspace, book, series, or pack cannot be resolved."""


DEFAULT_PACK: dict[str, Any] = {
    "slug": "default",
    "name": "Default",
    "antagonist_label": "antagonist",
    "antagonist_gate": True,
    "antagonist_on_page_by_pct_default": 0.3,
    "antagonist_on_page_by_default": 5,
    "antagonist_rule": "on-page early",
    "clock_required": False,
    "clue_kinds": ["technical", "human", "herring", "setup"],
    "deaths_expected": "onpage-allowed",
    "internal_arc_end": None,
    "threads_gate": "minimal",
    "braid_min_chapter_ratio": 0.5,
    "numbered_registry": False,
}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BookContextError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BookContextError(f"Expected JSON object in {path}")
    return data


def find_workspace_root(path: str | Path | None = None) -> Path | None:
    """Walk up from path looking for plotlint.json or a directory with authors/ and series/."""
    cur = Path(path or Path.cwd()).resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / "plotlint.json").is_file():
            return candidate
        if (candidate / "series").is_dir() and (candidate / "authors").is_dir():
            return candidate
    return None


def find_book_root(path: str | Path | None = None) -> Path | None:
    """Walk up from path looking for story-plan.json or canon.json."""
    cur = Path(path or Path.cwd()).resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / "story-plan.json").is_file():
            return candidate
        if (candidate / "canon.json").is_file() and (candidate / "working-copy").is_dir():
            return candidate
    return None


def list_books(workspace_root: str | Path | None = None) -> list[Path]:
    """Return sorted book root directories under workspace series/*/books/*."""
    ws = find_workspace_root(workspace_root)
    if ws is None:
        return []
    series_dir = ws / "series"
    if not series_dir.is_dir():
        return []
    books: list[Path] = []
    for sdir in sorted(p for p in series_dir.iterdir() if p.is_dir()):
        broot = sdir / "books"
        if not broot.is_dir():
            continue
        for bdir in sorted(p for p in broot.iterdir() if p.is_dir()):
            if (bdir / "story-plan.json").is_file() or (bdir / "canon.json").is_file():
                books.append(bdir.resolve())
    return books


def books_listing(workspace_root: str | Path | None = None) -> str:
    books = list_books(workspace_root)
    if not books:
        return "(no books found in workspace)"
    return "\n".join(f"  - {b}" for b in books)


def resolve_book(arg: str | Path | None = None, workspace_root: str | Path | None = None) -> Path:
    """Resolve an explicit path or relative book identifier into a validated book root."""
    if arg is not None:
        p = Path(arg)
        if p.exists():
            root = find_book_root(p)
            if root is not None:
                return root
            raise BookContextError(f"Path '{arg}' is not inside a PlotLint book directory.")
        ws = find_workspace_root(workspace_root)
        if ws is not None:
            for b in list_books(ws):
                if b.name == str(arg) or str(b).endswith(str(arg).rstrip("/")):
                    return b
        raise BookContextError(f"Book path '{arg}' does not exist.")

    found = find_book_root(Path.cwd())
    if found is not None:
        return found
    raise BookContextError("No book specified and current directory is not inside a book.")


def cli_book(arg: str | Path | None, usage: str) -> Path:
    """Resolve a book for CLI entrypoints with a clean usage error if unresolved."""
    try:
        return resolve_book(arg)
    except BookContextError as exc:
        listing = books_listing()
        raise BookContextError(f"{exc}\n{usage}\nAvailable books:\n{listing}") from exc


def load_pack(slug: str, workspace_root: str | Path | None = None) -> dict[str, Any]:
    """Load a genre pack by slug from workspace genres/ or built-in plotlint/data/genres/."""
    if not slug:
        return dict(DEFAULT_PACK)
    if workspace_root is not None:
        custom = Path(workspace_root) / "genres" / slug / "pack.json"
        if custom.is_file():
            data = dict(DEFAULT_PACK)
            data.update(_read_json(custom))
            return data
    builtin = GENRES_DIR / slug / "pack.json"
    if builtin.is_file():
        data = dict(DEFAULT_PACK)
        data.update(_read_json(builtin))
        return data
    raise BookContextError(f"Unknown genre pack '{slug}'. Available: {', '.join(available_packs(workspace_root))}")


def available_packs(workspace_root: str | Path | None = None) -> list[str]:
    slugs = set()
    if GENRES_DIR.is_dir():
        for d in GENRES_DIR.iterdir():
            if d.is_dir() and (d / "pack.json").is_file():
                slugs.add(d.name)
    if workspace_root is not None:
        custom_dir = Path(workspace_root) / "genres"
        if custom_dir.is_dir():
            for d in custom_dir.iterdir():
                if d.is_dir() and (d / "pack.json").is_file():
                    slugs.add(d.name)
    return sorted(slugs)


def load_style_pack(name: str, workspace_root: str | Path | None = None) -> dict[str, Any]:
    """Load a prose style pack JSON from workspace or built-in style-packs/."""
    if workspace_root is not None:
        custom = Path(workspace_root) / "style-packs" / f"{name}.json"
        if custom.is_file():
            return _read_json(custom)
    builtin = STYLE_PACKS_DIR / f"{name}.json"
    if builtin.is_file():
        return _read_json(builtin)
    raise BookContextError(f"Unknown style pack '{name}'.")


def series_dir_for(path: str | Path) -> Path | None:
    """Return enclosing series/<slug> directory if path lies inside one."""
    cur = Path(path).resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / "series.json").is_file():
            return candidate
    return None


def author_dir_for(path: str | Path) -> Path | None:
    """Resolve author directory via series.json or by walking up to author.json."""
    cur = Path(path).resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / "author.json").is_file():
            return candidate
    sdir = series_dir_for(cur)
    if sdir is not None:
        sdata = _read_json(sdir / "series.json")
        author_slug = sdata.get("author")
        ws = find_workspace_root(sdir)
        if author_slug and ws is not None:
            cand = ws / "authors" / author_slug
            if cand.is_dir():
                return cand
    return None


def pack_for_book(book_root: str | Path) -> dict[str, Any]:
    """Load the genre pack referenced by book.json or series.json."""
    root = resolve_book(book_root)
    ws = find_workspace_root(root)
    book_meta_path = root / "book.json"
    if book_meta_path.is_file():
        bmeta = _read_json(book_meta_path)
        if bmeta.get("genre_pack"):
            return load_pack(bmeta["genre_pack"], ws)
    sdir = series_dir_for(root)
    if sdir is not None and (sdir / "series.json").is_file():
        smeta = _read_json(sdir / "series.json")
        if smeta.get("genre_pack"):
            return load_pack(smeta["genre_pack"], ws)
    return dict(DEFAULT_PACK)


def load_context(book_root: str | Path) -> dict[str, Any]:
    """Return resolved workspace, author, series, book, canon, plan, and pack metadata."""
    root = resolve_book(book_root)
    ws = find_workspace_root(root)
    sdir = series_dir_for(root)
    adir = author_dir_for(root)

    book_meta = _read_json(root / "book.json") if (root / "book.json").is_file() else {}
    series_meta = _read_json(sdir / "series.json") if sdir and (sdir / "series.json").is_file() else {}
    author_meta = _read_json(adir / "author.json") if adir and (adir / "author.json").is_file() else {}
    plan = _read_json(root / "story-plan.json") if (root / "story-plan.json").is_file() else {}
    canon = _read_json(root / "canon.json") if (root / "canon.json").is_file() else {}
    pack = pack_for_book(root)

    return {
        "workspace": ws,
        "author_dir": adir,
        "author": author_meta,
        "series_dir": sdir,
        "series": series_meta,
        "book_dir": root,
        "book": book_meta,
        "plan": plan,
        "canon": canon,
        "pack": pack,
    }


def antagonist_block(plan: dict[str, Any], pack: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Resolve the normalized antagonist block from a Story Plan using genre pack defaults."""
    ant = plan.get("antagonist")
    if not isinstance(ant, dict):
        return None
    p = pack or DEFAULT_PACK
    out = dict(ant)
    out.setdefault("role", p.get("antagonist_label", "antagonist"))
    if "on_page_by_scene" not in out and "on_page_by_pct" not in out:
        if "on_page_by" in out and isinstance(out["on_page_by"], int):
            out["on_page_by_chapter"] = out["on_page_by"]
        elif p.get("antagonist_on_page_by_pct_default") is not None:
            out["on_page_by_pct"] = p["antagonist_on_page_by_pct_default"]
    return out


def book_threads(book_root: str | Path) -> list[dict[str, Any]]:
    """Return normalized subplot threads from canon.json or story-plan.json."""
    root = resolve_book(book_root)
    threads: list[dict[str, Any]] = []
    if (root / "canon.json").is_file():
        canon = _read_json(root / "canon.json")
        st = canon.get("subplot_threads")
        if isinstance(st, list):
            for idx, item in enumerate(st):
                if isinstance(item, dict) and "key" in item:
                    threads.append(dict(item))
                elif isinstance(item, str):
                    threads.append({"key": item, "label": item, "order": idx})
        elif isinstance(st, dict):
            for idx, (key, val) in enumerate(st.items()):
                if isinstance(val, dict):
                    entry = dict(val)
                    entry.setdefault("key", key)
                    entry.setdefault("order", idx)
                    threads.append(entry)
                else:
                    threads.append({"key": key, "label": str(val), "order": idx})
    return threads


def series_genre_expectations(path: str | Path) -> dict[str, Any]:
    """Read series-level story plan / genre_expectations configuration if present."""
    sdir = series_dir_for(path)
    if sdir is None:
        return {}
    sp_path = sdir / "series-plan.json"
    if sp_path.is_file():
        return _read_json(sp_path)
    smeta_path = sdir / "series.json"
    if smeta_path.is_file():
        return _read_json(smeta_path)
    return {}


def series_scrub_config(path: str | Path) -> Path | None:
    """Return series-level default scrub_config path named in series.json."""
    sdir = series_dir_for(path)
    if sdir is None:
        return None
    smeta = _read_json(sdir / "series.json")
    rel = smeta.get("scrub_config")
    if rel:
        cand = (sdir / rel).resolve()
        if cand.is_file():
            return cand
    return None


def series_rules_config(path: str | Path) -> Path | None:
    """Return series/<slug>/series-scrub.json if present."""
    sdir = series_dir_for(path)
    if sdir is None:
        return None
    cand = sdir / "series-scrub.json"
    return cand if cand.is_file() else None


def universe_rules_config(path: str | Path) -> Path | None:
    """Return authors/<slug>/universe/universe-scrub.json if present."""
    adir = author_dir_for(path)
    if adir is None:
        return None
    cand = adir / "universe" / "universe-scrub.json"
    return cand if cand.is_file() else None


def rule_chain(path: str | Path) -> list[Path]:
    """Return composition chain weakest-first: [universe-scrub.json?, series-scrub.json?]."""
    chain: list[Path] = []
    u = universe_rules_config(path)
    if u is not None:
        chain.append(u)
    s = series_rules_config(path)
    if s is not None:
        chain.append(s)
    return chain


def scene_files(book_root: str | Path, folder: str = "working-copy") -> list[Path]:
    """Return sorted scene markdown files in working-copy/ or manuscript/ matching SNN-*.md."""
    root = resolve_book(book_root)
    target = root / folder
    if not target.is_dir():
        return []
    files = sorted(target.glob("S[0-9][0-9]*-*.md"))
    if files:
        return files
    # Fallback for v1 chapter files if operating before migration
    return sorted(target.glob("[0-9][0-9]-*.md"))
