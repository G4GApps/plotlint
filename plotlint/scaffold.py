"""Workspace, author, series, book, and scene scaffolding plus live book status."""

from __future__ import annotations

import copy
import filecmp
import json
import re
from pathlib import Path
from typing import Any

from . import context as ctx


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "untitled"


def _write_json(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def init_workspace(
    target_dir: str | Path,
    *,
    author_name: str | None = None,
    series_title: str | None = None,
    genre_pack: str = "cozy-mystery",
) -> Path:
    """Create a clean PlotLint workspace with authors/, series/, genres/, and plotlint.json."""
    ws = Path(target_dir).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "authors").mkdir(exist_ok=True)
    (ws / "series").mkdir(exist_ok=True)
    (ws / "genres").mkdir(exist_ok=True)
    (ws / "style-packs").mkdir(exist_ok=True)

    manifest = ws / "plotlint.json"
    if not manifest.exists():
        _write_json(
            manifest,
            {
                "schema_version": 1,
                "default_genre_pack": genre_pack,
                "style_packs": ["universal", "en-us", "plain-spoken"],
            },
        )

    author_slug = None
    if author_name:
        adir = new_author(ws, author_name)
        author_slug = adir.name
        if series_title:
            new_series(ws, series_title, author_slug=author_slug, genre_pack=genre_pack)

    return ws


def new_author(
    workspace_root: str | Path,
    name: str,
    *,
    slug: str | None = None,
    tagline: str = "",
    bio: str = "",
) -> Path:
    """Scaffold authors/<slug>/author.json and universe/universe-scrub.json."""
    ws = Path(workspace_root).resolve()
    author_slug = slug or slugify(name)
    adir = ws / "authors" / author_slug
    adir.mkdir(parents=True, exist_ok=True)
    if not (adir / "author.json").exists():
        _write_json(
            adir / "author.json",
            {
                "name": name,
                "slug": author_slug,
                "tagline": tagline,
                "bio": bio,
                "website": "",
            },
        )
    universe_scrub = adir / "universe" / "universe-scrub.json"
    if not universe_scrub.exists():
        _write_json(
            universe_scrub,
            {
                "banned_names": [],
                "ruling_watch": [],
            },
        )
    return adir


def new_series(
    workspace_root: str | Path,
    title: str,
    *,
    author_slug: str,
    genre_pack: str = "cozy-mystery",
    slug: str | None = None,
) -> Path:
    """Scaffold series/<slug>/ with series.json, series-plan.json, series-scrub.json, and books/."""
    ws = Path(workspace_root).resolve()
    ctx.load_pack(genre_pack, ws)  # validates pack exists
    series_slug = slug or slugify(title)
    sdir = ws / "series" / series_slug
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "books").mkdir(exist_ok=True)

    if not (sdir / "series.json").exists():
        _write_json(
            sdir / "series.json",
            {
                "slug": series_slug,
                "title": title,
                "author": author_slug,
                "genre_pack": genre_pack,
                "blurb": "",
                "style_packs": ["universal", "en-us", "plain-spoken"],
            },
        )
    if not (sdir / "series-plan.json").exists():
        _write_json(
            sdir / "series-plan.json",
            {
                "$schema": "https://plotlint.com/schemas/series-plan.v1.schema.json",
                "schema_version": 1,
                "series_id": series_slug,
                "title": title,
                "brief": {
                    "premise_line": "",
                    "core_stakes": [],
                    "premise": "",
                },
                "ensemble_arcs": [],
                "series_threads": [],
                "books": [],
            },
        )
    if not (sdir / "series-scrub.json").exists():
        _write_json(
            sdir / "series-scrub.json",
            {
                "banned_names": [],
                "ruling_watch": [],
            },
        )
    return sdir


def new_book(
    workspace_root: str | Path,
    series_slug: str,
    title: str,
    *,
    number: int = 1,
    slug: str | None = None,
) -> Path:
    """Scaffold a v2 scene-first book directory under series/<series_slug>/books/."""
    ws = Path(workspace_root).resolve()
    sdir = ws / "series" / series_slug
    if not (sdir / "series.json").is_file():
        raise ctx.BookContextError(f"Series '{series_slug}' not found under {ws / 'series'}.")
    smeta = json.loads((sdir / "series.json").read_text(encoding="utf-8"))
    pack_slug = smeta.get("genre_pack") or "default"
    pack = ctx.load_pack(pack_slug, ws)

    book_slug = slug or f"{number:02d}-{slugify(title)}"
    bdir = sdir / "books" / book_slug
    for sub in ("working-copy", "manuscript", "story", "process", "exports"):
        (bdir / sub).mkdir(parents=True, exist_ok=True)

    if not (bdir / "book.json").exists():
        _write_json(
            bdir / "book.json",
            {
                "book_id": book_slug,
                "series_slug": series_slug,
                "number": number,
                "title": title,
                "subtitle": "",
                "status": "planned",
                "blurb": "",
                "cover_path": None,
                "store_links": {},
            },
        )

    if not (bdir / "story-plan.json").exists():
        plan = copy.deepcopy(pack.get("plan_skeleton") or {
            "schema_version": 2,
            "brief": {
                "genre": {
                    "primary_genre": "",
                    "internal_arc": "",
                    "timespan": "",
                    "setting_realism": "",
                    "prose_style": "",
                    "narrative_structure": "",
                },
                "pov": "",
                "protagonist_goals": {"external_goal": "", "internal_need": ""},
                "core_stakes": {"external": ["Justice"], "internal": []},
                "premise_line": "",
            },
            "genre_expectations": {"external": [], "internal": []},
            "antagonist": {"name": "", "token": "", "on_page_by_scene": "S04", "role": pack.get("antagonist_label", "antagonist")},
            "clock": {},
            "personal_stakes": {},
            "acts": [
                {
                    "id": "A1",
                    "name": "Act I — Setup",
                    "beats": {
                        "inciting": "",
                        "complication": "",
                        "turn": {"type": "action", "what": ""},
                        "dilemma": {"type": "hard-choice", "q": ""},
                        "climax": "",
                        "resolution": "",
                    },
                }
            ],
            "genre_milestones": [],
            "clues": [],
            "scenes": [],
            "chapters": [],
        })
        plan["schema_version"] = 2
        plan["book_id"] = book_slug
        plan["title"] = title
        ordered_plan = {
            "$schema": "https://plotlint.com/schemas/story-plan.v2.schema.json",
            **{k: v for k, v in plan.items() if k != "$schema"},
        }
        _write_json(bdir / "story-plan.json", ordered_plan)

    if not (bdir / "canon.json").exists():
        _write_json(
            bdir / "canon.json",
            {
                "required_beats": {},
                "embargo": [],
                "continuity": {"contradiction_patterns": []},
                "approved_names": {"cast": [], "places_brands": [], "whitelist": []},
                "character_tokens": {},
                "knowledge_gates": {},
                "document_contents": {},
                "subplot_threads": {},
                "subplot_beats": {},
                "scope": {"scene_separator": "* * *", "backlog": []},
            },
        )

    if not (bdir / "scrub-config.json").exists():
        _write_json(
            bdir / "scrub-config.json",
            {
                "style_packs": smeta.get("style_packs", ["universal", "en-us", "plain-spoken"]),
                "approved_literals": [],
                "stop_ngram_names": [],
                "epigram_ok": [],
                "pet_phrase_ok": [],
                "self_echo_ok": [],
                "long_echo_ok": [],
                "plain_speech_ok": [],
                "personify_watch_ok": [],
                "flat_rhythm_ok": [],
                "question_tag_ok": [],
                "run_on_ok": [],
                "banned_names": [],
                "ruling_watch": [],
            },
        )

    if not (bdir / "story" / "timeline.md").exists():
        _write_text(
            bdir / "story" / "timeline.md",
            f"# {title} — Timeline\n\n| Scene | Day | Time | Elapsed | Event |\n| --- | --- | --- | --- | --- |\n",
        )
    if not (bdir / "story" / "knowledge-ledger.md").exists():
        _write_text(
            bdir / "story" / "knowledge-ledger.md",
            f"# {title} — Knowledge Ledger\n\nRecord who learns which secret in which scene (`SNN`).\n",
        )
    if not (bdir / "story" / "chains.md").exists():
        _write_text(
            bdir / "story" / "chains.md",
            f"# {title} — Causal Chains\n\nTrack key causal chains from setup scene to payoff scene.\n",
        )

    return bdir


def new_scene(
    book_root: str | Path,
    title: str,
    *,
    act: str = "A1",
    chapter: int | None = None,
    pov: str = "",
    location: str = "",
    day: str = "Day 1",
    create_file: bool = True,
) -> dict[str, Any]:
    """Append a new sequential SNN scene to story-plan.json, optionally link to a chapter, and create working-copy/SNN-slug.md."""
    root = ctx.resolve_book(book_root)
    plan_path = root / "story-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    scenes = plan.setdefault("scenes", [])

    max_num = 0
    for sc in scenes:
        m = re.match(r"^S(\d+)$", sc.get("id", ""))
        if m:
            max_num = max(max_num, int(m.group(1)))
    next_num = max_num + 1
    scene_id = f"S{next_num:02d}"
    slug = slugify(title)

    scene_obj: dict[str, Any] = {
        "id": scene_id,
        "slug": slug,
        "title": title,
        "act": act,
        "pov": pov or plan.get("brief", {}).get("pov", ""),
        "location": location,
        "day": day,
        "timespan": "",
        "duration": "",
        "avatars": [],
        "mentioned_only": [],
        "event": "",
        "ext": ["-", "+"],
        "int": ["-", "+"],
        "beats": {
            "inciting": "",
            "complication": "",
            "turn": {"type": "action", "what": ""},
            "dilemma": {"type": "hard-choice", "q": ""},
            "climax": "",
            "resolution": "",
        },
        "clues_in": [],
        "clues_out": [],
        "threads": [],
        "rules": [],
        "status": "planned",
    }
    scenes.append(scene_obj)

    chapters = plan.setdefault("chapters", [])
    if chapter is not None:
        ch_entry = next((c for c in chapters if c.get("number") == chapter), None)
        if ch_entry is None:
            ch_entry = {"number": chapter, "title": f"Chapter {chapter}", "scenes": []}
            chapters.append(ch_entry)
            chapters.sort(key=lambda c: c.get("number", 0))
        ch_entry["scenes"].append(scene_id)
    elif not chapters:
        chapters.append({"number": 1, "title": "Chapter 1", "scenes": [scene_id]})
    else:
        chapters[-1]["scenes"].append(scene_id)

    _write_json(plan_path, plan)

    if create_file:
        wc_file = root / "working-copy" / f"{scene_id}-{slug}.md"
        if not wc_file.exists():
            _write_text(wc_file, f"<!-- {scene_id}: {title} -->\n\n")

    return scene_obj


def book_status(book_root: str | Path) -> dict[str, Any]:
    """Collect structured status of acts, scenes, chapters, and lock states for a book."""
    root = ctx.resolve_book(book_root)
    plan = json.loads((root / "story-plan.json").read_text(encoding="utf-8"))
    scenes = plan.get("scenes", [])
    chapters = plan.get("chapters", [])

    scene_to_chapter: dict[str, int] = {}
    for ch in chapters:
        for sid in ch.get("scenes", []):
            scene_to_chapter[sid] = ch.get("number", 0)

    wc_files: dict[str, Path] = {}
    for p in (root / "working-copy").glob("S[0-9][0-9]*-*.md"):
        sid = p.name.split("-", 1)[0]
        wc_files[sid] = p

    man_files: dict[str, Path] = {}
    for p in (root / "manuscript").glob("S[0-9][0-9]*-*.md"):
        sid = p.name.split("-", 1)[0]
        man_files[sid] = p

    scene_rows = []
    drafted = 0
    locked = 0
    total_words = 0

    for sc in scenes:
        sid = sc["id"]
        wc = wc_files.get(sid)
        man = man_files.get(sid)
        words = 0
        state = "planned"
        if wc is not None and wc.is_file():
            text = wc.read_text(encoding="utf-8")
            words = len(text.split())
            if words > 0:
                drafted += 1
                total_words += words
                state = "drafted"
            if man is not None and man.is_file() and filecmp.cmp(wc, man, shallow=False):
                state = "locked"
                locked += 1
        scene_rows.append(
            {
                "id": sid,
                "title": sc.get("title", ""),
                "act": sc.get("act", ""),
                "chapter": scene_to_chapter.get(sid),
                "state": state,
                "words": words,
                "wc_path": str(wc) if wc else None,
            }
        )

    return {
        "book_id": root.name,
        "title": plan.get("title", root.name),
        "schema_version": plan.get("schema_version", 1),
        "total_scenes": len(scenes),
        "total_chapters": len(chapters),
        "drafted": drafted,
        "locked": locked,
        "total_words": total_words,
        "scenes": scene_rows,
    }
