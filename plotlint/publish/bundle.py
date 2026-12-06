"""Author Bundle v1 exporter matching schemas/author-bundle.v1.schema.json."""

from __future__ import annotations

import datetime
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .. import context as ctx
from .assemble import assemble_book
from .epub import build_epub
from .txt import build_txt

_VALID_STATUSES = {"planned", "drafting", "ready", "published"}


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _clean_author(raw: dict[str, Any], fallback_slug: str = "author") -> dict[str, str]:
    out: dict[str, str] = {
        "name": str(raw.get("name") or "Unknown Author"),
        "slug": str(raw.get("slug") or fallback_slug),
    }
    for key in ("tagline", "bio", "website"):
        val = raw.get(key)
        if val is not None and str(val).strip():
            out[key] = str(val)
    return out


def _clean_series(raw: dict[str, Any], fallback_slug: str) -> dict[str, str]:
    out: dict[str, str] = {
        "slug": str(raw.get("slug") or fallback_slug),
        "title": str(raw.get("title") or fallback_slug),
        "genre_pack": str(raw.get("genre_pack") or "default"),
    }
    blurb = raw.get("blurb")
    if blurb is not None and str(blurb).strip():
        out["blurb"] = str(blurb)
    return out


def _extract_sample_excerpt(
    assembled: dict[str, Any] | None,
    spoiler_guard: dict[str, Any],
    status: str,
    max_paragraphs: int = 12,
) -> tuple[str | None, list[str] | None]:
    if not assembled:
        return None, None
    chapters = assembled.get("chapters") or []
    if not chapters:
        return None, None
    ch = chapters[0]
    ch_num = ch.get("number") or 1
    ch_title = str(ch.get("title") or "").strip()
    sample_title = f"Chapter {ch_num}" + (f" · {ch_title}" if ch_title else "")
    scenes = ch.get("scenes") or []
    if not scenes:
        return None, None

    guard_terms: list[str] = []
    if status != "published":
        if spoiler_guard.get("antagonist_name"):
            guard_terms.append(str(spoiler_guard["antagonist_name"]))
        for term in spoiler_guard.get("forbidden_terms") or []:
            if term:
                guard_terms.append(str(term))
    term_patterns = [
        re.compile(rf"(?<![\w]){re.escape(t)}(?![\w])", re.IGNORECASE)
        for t in guard_terms
        if t.strip()
    ]

    paragraphs: list[str] = []
    for raw_blk in re.split(r"\n{2,}", str(scenes[0]).replace("\r\n", "\n").strip()):
        blk = raw_blk.strip()
        if not blk or re.match(r"^(?:\*\s*){3,}$|^-{3,}$|^#", blk):
            continue
        flat = re.sub(r"\s*\n\s*", " ", blk)
        flat = re.sub(r"[*_`]", "", flat).strip()
        if not flat:
            continue
        if any(rx.search(flat) for rx in term_patterns):
            break
        paragraphs.append(flat)
        if len(paragraphs) >= max_paragraphs:
            break

    if not paragraphs:
        return None, None
    return sample_title, paragraphs


def _build_spoiler_guard(plan: dict[str, Any], canon: dict[str, Any]) -> dict[str, Any]:
    ant = plan.get("antagonist") if isinstance(plan.get("antagonist"), dict) else {}
    ant_name = str(ant.get("name") or "").strip()

    terms: list[str] = []
    seen: set[str] = set()
    if ant_name:
        terms.append(ant_name)
        seen.add(ant_name)

    embargo = canon.get("embargo") if isinstance(canon.get("embargo"), list) else []
    for entry in embargo:
        if isinstance(entry, dict) and entry.get("term"):
            term = str(entry["term"]).strip()
            if term and term not in seen:
                terms.append(term)
                seen.add(term)

    guard: dict[str, Any] = {"forbidden_terms": terms}
    if ant_name:
        guard["antagonist_name"] = ant_name
    return guard


def export_bundle(
    workspace_or_book: str | Path,
    *,
    out_dir: str | Path | None = None,
    include_artifacts: bool = True,
    source: str = "auto",
    book_root: str | Path | None = None,
) -> dict[str, Any]:
    """Export an Author Bundle v1 JSON (and optional EPUB/TXT artifacts) for a workspace or book."""
    start_path = Path(workspace_or_book).resolve()
    ws = ctx.find_workspace_root(start_path)

    target_book: Path | None = None
    if book_root is not None:
        target_book = ctx.resolve_book(book_root, ws)
    else:
        target_book = ctx.find_book_root(start_path)

    if ws is None and target_book is not None:
        ws = ctx.find_workspace_root(target_book)

    if target_book is not None:
        book_dirs = [target_book]
    elif ws is not None:
        book_dirs = ctx.list_books(ws)
    else:
        raise ctx.BookContextError(
            f"Could not resolve a PlotLint workspace or book from '{workspace_or_book}'."
        )

    base_out = ws or target_book
    assert base_out is not None
    dest_dir = Path(out_dir).resolve() if out_dir is not None else (base_out / "exports" / "bundle")
    dest_dir.mkdir(parents=True, exist_ok=True)

    author_obj: dict[str, str] | None = None
    series_map: dict[str, dict[str, str]] = {}
    books_payload: list[dict[str, Any]] = []

    for bdir in book_dirs:
        context = ctx.load_context(bdir)
        book_meta: dict[str, Any] = context["book"]
        series_meta: dict[str, Any] = context["series"]
        author_meta: dict[str, Any] = context["author"]
        plan: dict[str, Any] = context["plan"]
        canon: dict[str, Any] = context["canon"]

        if author_obj is None and author_meta:
            adir = context.get("author_dir")
            author_obj = _clean_author(author_meta, adir.name if adir else "author")

        sdir = context.get("series_dir")
        series_slug = str(
            book_meta.get("series_slug")
            or series_meta.get("slug")
            or (sdir.name if sdir else "default")
        )
        if series_slug not in series_map:
            series_map[series_slug] = _clean_series(series_meta, series_slug)

        book_id = str(book_meta.get("book_id") or plan.get("book_id") or bdir.name)
        number = max(1, int(book_meta.get("number") or 1))
        title = str(book_meta.get("title") or plan.get("title") or book_id)
        status = str(book_meta.get("status") or "planned")
        if status not in _VALID_STATUSES:
            status = "drafting"

        assembled: dict[str, Any] | None = None
        try:
            assembled = assemble_book(bdir, source=source)
        except FileNotFoundError:
            assembled = None

        if assembled is not None:
            word_count = int(assembled["word_count"])
            scene_count = int(assembled["scene_count"])
            chapter_count = int(assembled["chapter_count"])
        else:
            word_count = 0
            scene_count = len(plan.get("scenes") or [])
            chapter_count = len(plan.get("chapters") or [])

        artifacts_obj: dict[str, str | None] = {
            "epub_path": None,
            "txt_path": None,
            "print_pdf_path": None,
        }
        cover_out_path: str | None = None
        raw_cover = book_meta.get("cover_path")
        if raw_cover:
            cpath = Path(str(raw_cover))
            src_cover = cpath if cpath.is_absolute() else (bdir / cpath)
            if not src_cover.is_file() and ws is not None:
                src_cover = ws / cpath
            if src_cover.is_file() and include_artifacts:
                art_dir = dest_dir / "artifacts" / book_id
                art_dir.mkdir(parents=True, exist_ok=True)
                copied_cover = art_dir / src_cover.name
                shutil.copy2(src_cover, copied_cover)
                cover_out_path = f"artifacts/{book_id}/{src_cover.name}"
            else:
                cover_out_path = str(raw_cover)

        if include_artifacts and assembled is not None:
            art_dir = dest_dir / "artifacts" / book_id
            art_dir.mkdir(parents=True, exist_ok=True)
            epub_file = art_dir / f"{book_id}.epub"
            txt_file = art_dir / f"{book_id}.txt"
            build_epub(bdir, out_path=epub_file, source=source)
            build_txt(bdir, out_path=txt_file, source=source)
            artifacts_obj["epub_path"] = f"artifacts/{book_id}/{book_id}.epub"
            artifacts_obj["txt_path"] = f"artifacts/{book_id}/{book_id}.txt"

        spoiler_guard = _build_spoiler_guard(plan, canon)
        sample_title, sample_excerpt = _extract_sample_excerpt(assembled, spoiler_guard, status)
        if sample_title and sample_excerpt:
            artifacts_obj["sample_title"] = sample_title
            artifacts_obj["sample_excerpt"] = sample_excerpt

        store_links = {
            str(k): str(v)
            for k, v in (book_meta.get("store_links") or {}).items()
            if v is not None
        }

        book_entry: dict[str, Any] = {
            "book_id": book_id,
            "series_slug": series_slug,
            "number": number,
            "title": title,
            "status": status,
            "cover_path": cover_out_path,
            "word_count": word_count,
            "scene_count": scene_count,
            "chapter_count": chapter_count,
            "store_links": store_links,
            "artifacts": artifacts_obj,
            "spoiler_guard": spoiler_guard,
        }
        if book_meta.get("subtitle"):
            book_entry["subtitle"] = str(book_meta["subtitle"])
        if book_meta.get("blurb"):
            book_entry["blurb"] = str(book_meta["blurb"])

        books_payload.append(book_entry)

    if author_obj is None:
        if ws is not None and (ws / "authors").is_dir():
            for af in sorted((ws / "authors").glob("*/author.json")):
                author_obj = _clean_author(_read_json(af), af.parent.name)
                break
        if author_obj is None:
            author_obj = {"name": "Unknown Author", "slug": "unknown-author"}

    bundle: dict[str, Any] = {
        "schema_version": "author-bundle/v1",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "author": author_obj,
        "series": list(series_map.values()),
        "books": books_payload,
    }

    validated = False
    schema_path = ctx.SCHEMAS_DIR / "author-bundle.v1.schema.json"
    if schema_path.is_file():
        try:
            import jsonschema  # type: ignore[import-not-found]

            schema = _read_json(schema_path)
            jsonschema.validate(instance=bundle, schema=schema)
            validated = True
        except ImportError:
            validated = False

    bundle_path = dest_dir / "bundle.json"
    bundle_path.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "bundle_path": str(bundle_path),
        "out_dir": str(dest_dir),
        "books": len(books_payload),
        "validated": validated,
        "bundle": bundle,
    }


def _resolve_press_site_dir(
    workspace_or_book: str | Path,
    press_site_dir: str | Path | None,
) -> Path:
    start_path = Path(workspace_or_book).resolve()
    ws = ctx.find_workspace_root(start_path)
    if ws is None:
        tb = ctx.find_book_root(start_path)
        if tb is not None:
            ws = ctx.find_workspace_root(tb)

    if press_site_dir is not None:
        raw = Path(press_site_dir).expanduser()
        site_dir = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
    else:
        raw_cfg = None
        if ws is not None and (ws / "plotlint.json").is_file():
            manifest = _read_json(ws / "plotlint.json")
            raw_cfg = manifest.get("press_site_dir")
        if not raw_cfg or not str(raw_cfg).strip():
            raise ctx.BookContextError(
                "Press site directory not provided and plotlint.json does not define 'press_site_dir'."
            )
        cfg_path = Path(str(raw_cfg).strip()).expanduser()
        site_dir = cfg_path.resolve() if cfg_path.is_absolute() or ws is None else (ws / cfg_path).resolve()

    if not site_dir.is_dir():
        raise FileNotFoundError(f"PlotLint Press site directory not found: {site_dir}")
    return site_dir


def _resolve_press_command(press_bin: str | Path | None) -> list[str]:
    resolved: Path | None = None
    if press_bin is not None:
        cand = Path(press_bin).expanduser()
        if cand.exists():
            resolved = cand.resolve()
        else:
            found = shutil.which(str(press_bin))
            if found:
                resolved = Path(found).resolve()
        if resolved is None:
            raise FileNotFoundError(f"PlotLint Press CLI not found: {press_bin}")
    else:
        which_bin = shutil.which("plotlint-press")
        if which_bin:
            resolved = Path(which_bin).resolve()
        else:
            candidates = [
                Path(__file__).resolve().parents[3] / "plotlint-press" / "bin" / "plotlint-press.mjs",
                Path.home() / "Developer" / "plotlint-press" / "bin" / "plotlint-press.mjs",
            ]
            for cand in candidates:
                if cand.is_file():
                    resolved = cand.resolve()
                    break
        if resolved is None:
            raise FileNotFoundError(
                "Could not locate 'plotlint-press' CLI on PATH or in sibling plotlint-press repository."
            )

    if resolved.suffix in {".mjs", ".js"}:
        node_bin = shutil.which("node")
        if node_bin:
            return [node_bin, str(resolved)]
    return [str(resolved)]


def _format_proc_output(proc: subprocess.CompletedProcess[str]) -> str:
    parts = [p.strip() for p in (proc.stdout, proc.stderr) if p and p.strip()]
    return "\n".join(parts)


def sync_to_press(
    workspace_or_book: str | Path,
    press_site_dir: str | Path | None = None,
    *,
    press_bin: str | Path | None = None,
    source: str = "auto",
) -> dict[str, Any]:
    """Export an Author Bundle v1 to a temporary directory and import + check it in PlotLint Press."""
    site_dir = _resolve_press_site_dir(workspace_or_book, press_site_dir)
    cmd_prefix = _resolve_press_command(press_bin)

    with tempfile.TemporaryDirectory(prefix="plotlint-press-sync-") as tmp_dir:
        bundle_res = export_bundle(
            workspace_or_book,
            out_dir=tmp_dir,
            include_artifacts=True,
            source=source,
        )
        import_proc = subprocess.run(
            [*cmd_prefix, "import", tmp_dir, "--site-dir", str(site_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        import_output = _format_proc_output(import_proc)
        if import_proc.returncode != 0:
            return {
                "ok": False,
                "press_site_dir": str(site_dir),
                "books": int(bundle_res["books"]),
                "import_output": import_output,
                "check_output": "",
            }

        check_proc = subprocess.run(
            [*cmd_prefix, "check", "--site-dir", str(site_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        check_output = _format_proc_output(check_proc)

    return {
        "ok": import_proc.returncode == 0 and check_proc.returncode == 0,
        "press_site_dir": str(site_dir),
        "books": int(bundle_res["books"]),
        "import_output": import_output,
        "check_output": check_output,
    }
