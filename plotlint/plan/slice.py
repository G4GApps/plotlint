"""Scene and chapter structural brief builder for Story Plan v2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import milestone_scene_ids, scene_index_map, scene_thread_keys


def _build_scene_brief_data(
    context: dict[str, Any],
    scene_id: str,
) -> dict[str, Any]:
    plan = context["plan"]
    canon = context["canon"]
    pack = context["pack"]

    scenes = plan.get("scenes") or []
    s_idx = scene_index_map(plan)
    if scene_id not in s_idx:
        raise ValueError(f"Scene '{scene_id}' not found in story-plan.json")

    pos = s_idx[scene_id]
    scene = scenes[pos]

    act_id = str(scene.get("act") or "")
    act = next((a for a in (plan.get("acts") or []) if a.get("id") == act_id), None)

    chapter_info = None
    for ch in plan.get("chapters") or []:
        if scene_id in (ch.get("scenes") or []):
            chapter_info = {
                "number": ch.get("number"),
                "title": ch.get("title", ""),
                "scenes": list(ch.get("scenes") or []),
            }
            break

    clues = plan.get("clues") or []
    clues_plant = [c for c in clues if c.get("intro_scene") == scene_id]
    clues_payoff = [c for c in clues if c.get("pays_scene") == scene_id]
    milestones = [m for m in (plan.get("genre_milestones") or []) if scene_id in milestone_scene_ids(m)]

    clk = plan.get("clock") or {}
    clock_info = None
    if clk:
        intro = clk.get("intro_scene")
        expires = clk.get("expires_scene")
        active = False
        if intro in s_idx and expires in s_idx:
            active = s_idx[intro] <= pos <= s_idx[expires]
        clock_info = {
            "active": active,
            "type": clk.get("type", ""),
            "intro_scene": intro,
            "expires_scene": expires,
            "anchor": clk.get("anchor", ""),
        }

    ant = ctx.antagonist_block(plan, pack) if pack.get("antagonist_gate", True) else None
    ant_info = None
    if ant:
        by_scene = ant.get("on_page_by_scene")
        due_by_here = by_scene in s_idx and pos <= s_idx[by_scene] if by_scene else False
        ant_info = {
            "name": ant.get("name", ""),
            "token": ant.get("token", ""),
            "role": ant.get("role", pack.get("antagonist_label", "antagonist")),
            "on_page_by_scene": by_scene,
            "due_by_here": due_by_here,
        }

    thread_meta = {}
    st = canon.get("subplot_threads")
    if isinstance(st, dict):
        thread_meta = {k: (v.get("label", k) if isinstance(v, dict) else str(v)) for k, v in st.items()}
    elif isinstance(st, list):
        for item in st:
            if isinstance(item, dict) and item.get("key"):
                thread_meta[item["key"]] = item.get("label", item["key"])

    raw_threads = scene.get("threads") or []
    active_threads: list[dict[str, Any]] = []
    if raw_threads:
        for item in raw_threads:
            if isinstance(item, dict):
                key = str(item.get("key") or item.get("thread") or "")
                active_threads.append(
                    {
                        "key": key,
                        "label": thread_meta.get(key, key),
                        "beat": item.get("beat", ""),
                        "rest": item.get("rest", ""),
                    }
                )
            elif isinstance(item, str):
                active_threads.append({"key": item, "label": thread_meta.get(item, item), "beat": "", "rest": ""})
    else:
        for key in scene_thread_keys(scene, canon):
            active_threads.append({"key": key, "label": thread_meta.get(key, key), "beat": "", "rest": ""})

    required_beats = list((canon.get("required_beats") or {}).get(scene_id) or [])

    embargo_active: list[dict[str, Any]] = []
    embargo_unlocked: list[dict[str, Any]] = []
    for item in canon.get("embargo") or []:
        if not isinstance(item, dict):
            continue
        rev = item.get("reveal_scene")
        if rev in s_idx:
            if pos < s_idx[rev]:
                embargo_active.append(dict(item))
            elif pos == s_idx[rev]:
                embargo_unlocked.append(dict(item))

    brief_obj = plan.get("brief") or {}
    return {
        "book_id": plan.get("book_id") or context["book_dir"].name,
        "title": plan.get("title", ""),
        "scene_id": scene_id,
        "premise_line": brief_obj.get("premise_line", ""),
        "pov": scene.get("pov") or brief_obj.get("pov", ""),
        "chapter": chapter_info,
        "act": act,
        "scene": dict(scene),
        "beats": scene.get("beats"),
        "stakes_shifts": {"ext": scene.get("ext"), "int": scene.get("int")},
        "clues_in": list(scene.get("clues_in") or []),
        "clues_out": list(scene.get("clues_out") or []),
        "clues_plant": clues_plant,
        "clues_payoff": clues_payoff,
        "genre_milestones": milestones,
        "clock": clock_info,
        "antagonist": ant_info,
        "threads": active_threads,
        "required_beats": required_beats,
        "embargo_active": embargo_active,
        "embargo_unlocked": embargo_unlocked,
        "rules": list(scene.get("rules") or []),
    }


def slice_scene(book_root: str | Path, scene_id: str) -> dict[str, Any]:
    """Extract the full structural drafting brief for a single scene (SNN)."""
    context = ctx.load_context(book_root)
    return _build_scene_brief_data(context, scene_id)


def slice_chapter(book_root: str | Path, chapter_number: int) -> dict[str, Any]:
    """Extract the structural drafting brief for a chapter container and its scenes."""
    context = ctx.load_context(book_root)
    plan = context["plan"]
    chapters = plan.get("chapters") or []
    ch = next((c for c in chapters if c.get("number") == chapter_number), None)
    if ch is None:
        raise ValueError(f"Chapter {chapter_number} not found in story-plan.json")

    scene_briefs = [_build_scene_brief_data(context, str(sid)) for sid in (ch.get("scenes") or [])]

    seen_keys: set[str] = set()
    chapter_threads: list[str] = []
    for sb in scene_briefs:
        for t in sb["threads"]:
            k = t.get("key")
            if k and not t.get("rest") and k not in seen_keys:
                seen_keys.add(k)
                chapter_threads.append(k)

    embargo_active: list[dict[str, Any]] = []
    if scene_briefs:
        # Terms still embargoed across every scene in this chapter
        active_sets = [{(e.get("term", ""), e.get("reveal_scene", "")) for e in sb["embargo_active"]} for sb in scene_briefs]
        common = set.intersection(*active_sets) if active_sets else set()
        for e in scene_briefs[0]["embargo_active"]:
            if (e.get("term", ""), e.get("reveal_scene", "")) in common:
                embargo_active.append(dict(e))

    return {
        "book_id": plan.get("book_id") or context["book_dir"].name,
        "title": plan.get("title", ""),
        "chapter": dict(ch),
        "premise_line": (plan.get("brief") or {}).get("premise_line", ""),
        "scenes": scene_briefs,
        "threads": chapter_threads,
        "embargo_active": embargo_active,
    }


def _format_beats_lines(brief_obj: dict[str, Any] | None, indent: str = "  ") -> list[str]:
    if not brief_obj:
        return [f"{indent}Scene Beat Arc: (not yet defined)"]
    turn_obj = brief_obj.get("turn") or {}
    dilemma_obj = brief_obj.get("dilemma") or {}
    return [
        f"{indent}inciting:      {brief_obj.get('inciting', '')}",
        f"{indent}complication:  {brief_obj.get('complication', '')}",
        f"{indent}key turn: [{turn_obj.get('type', '?')}] {turn_obj.get('what', '')}",
        f"{indent}dilemma:        [{dilemma_obj.get('type', '?')}] {dilemma_obj.get('q', '')}",
        f"{indent}climax:        {brief_obj.get('climax', '')}",
        f"{indent}resolution:    {brief_obj.get('resolution', '')}",
    ]


def format_scene_brief(data: dict[str, Any]) -> str:
    """Format a slice_scene dict into a human-readable drafting brief."""
    sc = data.get("scene") or {}
    act = data.get("act") or {}
    lines = [
        f"=== Scene Brief: {data['scene_id']} — {sc.get('title', '')} ===",
        f"Book: {data.get('title') or data.get('book_id')} | POV: {data.get('pov', '')}",
        f"Premise line: {data.get('premise_line', '')}",
        f"Location: {sc.get('location', '')} | Day: {sc.get('day', '')} {sc.get('time', '')}".rstrip(),
        f"Event: {sc.get('event', '')}",
    ]
    shifts = data.get("stakes_shifts") or {}
    lines.append(f"Stakes shifts: ext {shifts.get('ext')} | int {shifts.get('int')}")

    if act:
        lines.append(f"\nAct {act.get('id', '')} ({act.get('name', '')}) Scene Beat Arc:")
        lines.extend(_format_beats_lines(act.get("beats")))

    lines.append("\nScene Beat Arc:")
    lines.extend(_format_beats_lines(data.get("beats")))

    if data.get("clues_in") or data.get("clues_out"):
        lines.append(f"\nClue Flow: in={data.get('clues_in')} | out={data.get('clues_out')}")
    if data.get("clues_plant"):
        lines.append("Plant clues here:")
        for c in data["clues_plant"]:
            lines.append(f"  - {c['id']} ({c['kind']} -> {c['pays_scene']}): {c.get('anchor', '')}")
    if data.get("clues_payoff"):
        lines.append("Payoff clues here:")
        for c in data["clues_payoff"]:
            lines.append(f"  - {c['id']} ({c['kind']} <- {c['intro_scene']}): {c.get('anchor', '')}")

    if data.get("genre_milestones"):
        lines.append("\nGenre Milestones:")
        for m in data["genre_milestones"]:
            lines.append(f"  - [{m.get('axis')}] {m.get('id')}: {m.get('anchor', '')}")

    clk = data.get("clock")
    if clk and clk.get("active"):
        lines.append(
            f"\nClock ACTIVE: {clk.get('type')} ({clk.get('intro_scene')}..{clk.get('expires_scene')})"
            + (f" — {clk['anchor']}" if clk.get("anchor") else "")
        )

    ant = data.get("antagonist")
    if ant and ant.get("name"):
        due = " [DUE BY HERE]" if ant.get("due_by_here") else ""
        lines.append(
            f"Antagonist ({ant.get('role')}): {ant.get('name')} (by {ant.get('on_page_by_scene')}){due}"
        )

    if data.get("threads"):
        lines.append("\nThreads:")
        for t in data["threads"]:
            beat = t.get("beat") or (f"REST: {t['rest']}" if t.get("rest") else "")
            lines.append(f"  - {t['key']} ({t.get('label', '')}): {beat}")

    if data.get("required_beats"):
        lines.append("\nRequired Beats (canon.json):")
        for b in data["required_beats"]:
            lines.append(f"  - {b}")

    if data.get("embargo_active"):
        lines.append("\nActive Embargo (DO NOT REVEAL YET):")
        for e in data["embargo_active"]:
            lines.append(f"  - term '{e.get('term')}' locked until {e.get('reveal_scene')}: {e.get('secret', '')}")

    if data.get("rules"):
        lines.append("\nScene Rules:")
        for r in data["rules"]:
            lines.append(f"  - {r}")

    return "\n".join(lines)


def format_chapter_brief(data: dict[str, Any]) -> str:
    """Format a slice_chapter dict into a human-readable chapter brief."""
    ch = data.get("chapter") or {}
    lines = [
        f"=== Chapter {ch.get('number', '?')}: {ch.get('title', '')} ===",
        f"Book: {data.get('title') or data.get('book_id')}",
        f"Premise line: {data.get('premise_line', '')}",
        f"Scenes: {', '.join(ch.get('scenes') or [])}",
        f"Threads braided: {', '.join(data.get('threads') or []) or '(none)'}",
    ]
    if data.get("embargo_active"):
        lines.append("Embargoed throughout chapter:")
        for e in data["embargo_active"]:
            lines.append(f"  - '{e.get('term')}' (until {e.get('reveal_scene')})")

    for sb in data.get("scenes") or []:
        lines.append("")
        lines.append(format_scene_brief(sb))

    return "\n".join(lines)
