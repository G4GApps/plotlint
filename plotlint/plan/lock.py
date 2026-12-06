"""Scene lock gate, object sweep, and promise scan for Story Plan v2."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Callable

from .. import context as ctx
from ._common import (
    issue,
    milestone_scene_ids,
    scene_index_map,
    scene_markdown_map,
    scene_thread_keys,
    write_json,
)
from .lint import lint_book
from .regression import run_regression
from .timeline import check_timeline

DEFERRAL_PATTERNS = [
    ("stated-future", re.compile(r"\b(?:I|we)\s+(?:will|shall)\s+(?:know|see|find out)\b|\bwe(?:'ll| will) see\b", re.I)),
    ("left-open", re.compile(r"\bleft\s+(?:it|things)\s+open\b|\bstill open\b|\bstays open\b|\bunclaimed\b", re.I)),
    ("deferred", re.compile(r"\banother (?:time|day) for that\b|\btake some time\b|\bnever mentioned it again\b", re.I)),
]


def lock_scene(
    book_root: str | Path,
    scene_id: str,
    *,
    force: bool = False,
    scrub_checker: Callable[[Path], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Gate and lock a single scene from working-copy/ into manuscript/."""
    root = ctx.resolve_book(book_root)
    plan_path = root / "story-plan.json"
    context = ctx.load_context(root)
    plan = context["plan"]

    scenes = plan.get("scenes") or []
    target_scene = next((s for s in scenes if isinstance(s, dict) and s.get("id") == scene_id), None)
    if target_scene is None:
        return {
            "ok": False,
            "locked": False,
            "scene_id": scene_id,
            "errors": [issue("LOCK-SCENE", scene_id, f"scene '{scene_id}' not found in story-plan.json")],
            "checks": {},
        }

    wc_map = scene_markdown_map(root, folder="working-copy")
    wc_path = wc_map.get(scene_id)
    if wc_path is None or not wc_path.is_file():
        return {
            "ok": False,
            "locked": False,
            "scene_id": scene_id,
            "errors": [issue("LOCK-FILE", scene_id, f"working-copy markdown for '{scene_id}' does not exist")],
            "checks": {},
        }

    lint_res = lint_book(root)
    reg_res = run_regression(root, folder="working-copy", scene_id=scene_id)
    tl_res = check_timeline(root)

    checks: dict[str, Any] = {
        "lint": lint_res,
        "regression": reg_res,
        "timeline": tl_res,
    }
    errors: list[dict[str, str]] = []
    for name, res in checks.items():
        if not res.get("ok"):
            for err in res.get("errors") or []:
                errors.append(issue(f"LOCK-{name.upper()}", err.get("scope", scene_id), err.get("message", "")))

    if scrub_checker is not None:
        scrub_res = scrub_checker(wc_path)
        checks["scrub"] = scrub_res
        if not isinstance(scrub_res, dict) or not scrub_res.get("ok", False):
            scrub_errs = scrub_res.get("errors") if isinstance(scrub_res, dict) else None
            if isinstance(scrub_errs, list) and scrub_errs:
                for se in scrub_errs:
                    msg = se.get("message", str(se)) if isinstance(se, dict) else str(se)
                    errors.append(issue("LOCK-SCRUB", scene_id, msg))
            else:
                errors.append(issue("LOCK-SCRUB", scene_id, "scrub_checker failed"))

    if errors and not force:
        return {
            "ok": False,
            "locked": False,
            "scene_id": scene_id,
            "errors": errors,
            "checks": checks,
        }

    man_dir = root / "manuscript"
    man_dir.mkdir(parents=True, exist_ok=True)
    dest_path = man_dir / wc_path.name
    shutil.copy2(wc_path, dest_path)

    target_scene["status"] = "locked"
    write_json(plan_path, plan)

    return {
        "ok": True,
        "locked": True,
        "forced": bool(force and errors),
        "scene_id": scene_id,
        "manuscript_path": str(dest_path),
        "errors": errors,
        "checks": checks,
    }


def object_sweep(book_root: str | Path) -> dict[str, Any]:
    """Verify clues, documented props, and optional registries introduce and pay off cleanly."""
    context = ctx.load_context(book_root)
    book_dir = context["book_dir"]
    plan = context["plan"]
    canon = context["canon"]

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    items: list[dict[str, Any]] = []

    s_idx = scene_index_map(plan)
    scenes_by_id = {str(s["id"]): s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id")}
    wc_map = scene_markdown_map(book_dir, folder="working-copy")
    wc_texts = {sid: p.read_text(encoding="utf-8") for sid, p in wc_map.items() if p.is_file()}

    for clue in plan.get("clues") or []:
        if not isinstance(clue, dict):
            continue
        cid = str(clue.get("id") or "?")
        kind = str(clue.get("kind") or "")
        intro = str(clue.get("intro_scene") or "")
        pays = str(clue.get("pays_scene") or "")

        valid_order = intro in s_idx and pays in s_idx and s_idx[intro] < s_idx[pays]
        if not valid_order:
            errors.append(
                issue("OBJ-CLUE", cid, f"clue '{cid}' has invalid window ({intro!r} -> {pays!r})")
            )

        wired_out = intro in scenes_by_id and cid in (scenes_by_id[intro].get("clues_out") or [])
        wired_in = pays in scenes_by_id and cid in (scenes_by_id[pays].get("clues_in") or [])
        if valid_order and kind not in {"setup", "herring"}:
            if not wired_out or not wired_in:
                warnings.append(
                    issue("OBJ-WIRING", cid, f"clue '{cid}' wiring incomplete (clues_out={wired_out}, clues_in={wired_in})")
                )

        items.append(
            {
                "id": cid,
                "kind": kind or "clue",
                "intro_scene": intro,
                "pays_scene": pays,
                "resolved": valid_order,
            }
        )

    for doc_key, spec in (canon.get("document_contents") or {}).items():
        if not isinstance(spec, dict):
            continue
        must = spec.get("must_contain")
        phrases = [must] if isinstance(must, str) else list(must or [])
        target_scenes = [str(s) for s in (spec.get("scenes") or [])]
        doc_ok = True
        for sid in target_scenes:
            if sid not in s_idx:
                errors.append(issue("OBJ-DOC", doc_key, f"document '{doc_key}' references unknown scene '{sid}'"))
                doc_ok = False
                continue
            if sid in wc_texts:
                for phrase in phrases:
                    if phrase and str(phrase).lower() not in wc_texts[sid].lower():
                        errors.append(
                            issue("OBJ-DOC", f"{doc_key}:{sid}", f"document '{doc_key}' missing '{phrase}' in {sid}")
                        )
                        doc_ok = False
        items.append(
            {
                "id": doc_key,
                "kind": "document",
                "scenes": target_scenes,
                "resolved": doc_ok,
            }
        )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "items": items,
        "stats": {
            "book_id": plan.get("book_id") or book_dir.name,
            "items_checked": len(items),
        },
    }


def promise_scan(book_root: str | Path) -> dict[str, Any]:
    """Check that subplot threads, genre promises, and stakes resolve cleanly."""
    context = ctx.load_context(book_root)
    book_dir = context["book_dir"]
    plan = context["plan"]
    canon = context["canon"]

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    scenes = [s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id")]
    s_idx = scene_index_map(plan)
    acts = [a for a in (plan.get("acts") or []) if isinstance(a, dict) and a.get("id")]
    final_act_id = str(acts[-1]["id"]) if acts else ""

    declared_threads: dict[str, dict[str, Any]] = {}
    for th in ctx.book_threads(book_dir):
        declared_threads[str(th["key"])] = th

    thread_spans: dict[str, dict[str, Any]] = {}
    for pos, sc in enumerate(scenes):
        sid = str(sc["id"])
        act_id = str(sc.get("act") or "")
        for key in scene_thread_keys(sc, canon):
            entry = thread_spans.setdefault(
                key,
                {
                    "first_scene": sid,
                    "last_scene": sid,
                    "first_idx": pos,
                    "last_idx": pos,
                    "last_act": act_id,
                    "scenes": [],
                },
            )
            entry["last_scene"] = sid
            entry["last_idx"] = pos
            entry["last_act"] = act_id
            entry["scenes"].append(sid)

    for key, span in thread_spans.items():
        meta = declared_threads.get(key, {})
        is_open = bool(meta.get("open")) or meta.get("status") == "open"
        if final_act_id and span["last_act"] != final_act_id and not is_open:
            errors.append(
                issue(
                    "PROMISE-THREAD",
                    key,
                    f"thread '{key}' last appears in {span['last_scene']} (act {span['last_act']}) "
                    f"before final act {final_act_id} and is not marked open",
                )
            )

    for key, meta in declared_threads.items():
        if key not in thread_spans and not meta.get("open"):
            errors.append(issue("PROMISE-THREAD", key, f"declared thread '{key}' has no beats in scenes[]"))

    for ms in plan.get("genre_milestones") or []:
        if not isinstance(ms, dict):
            continue
        mid = str(ms.get("id") or "?")
        sids = milestone_scene_ids(ms)
        if not sids or any(sid not in s_idx for sid in sids):
            errors.append(issue("PROMISE-MILESTONE", mid, f"genre milestone '{mid}' has unresolved scene(s): {sids}"))

    candidates: list[dict[str, Any]] = []
    wc_map = scene_markdown_map(book_dir, folder="working-copy")
    for sid, path in wc_map.items():
        if not path.is_file():
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for label, pat in DEFERRAL_PATTERNS:
                if pat.search(line):
                    candidates.append(
                        {
                            "scene_id": sid,
                            "line": lineno,
                            "kind": label,
                            "text": line.strip(),
                        }
                    )
                    break

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "threads": thread_spans,
        "candidates": candidates,
        "stats": {
            "book_id": plan.get("book_id") or book_dir.name,
            "threads_tracked": len(thread_spans),
            "prose_candidates": len(candidates),
        },
    }
