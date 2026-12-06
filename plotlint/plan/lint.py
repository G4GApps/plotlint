"""True Scene-First Story Plan v2 linter."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import (
    VALID_SHIFTS,
    issue,
    milestone_scene_ids,
    scene_index_map,
    scene_thread_keys,
    validate_beats,
)

BRIEF_GENRE_AXES = (
    "primary_genre",
    "internal_arc",
    "timespan",
    "setting_realism",
    "prose_style",
    "narrative_structure",
)
NON_REVEAL_CLUE_KINDS = {"setup", "herring"}


def _check_brief(plan: dict[str, Any], errors: list[dict[str, str]]) -> None:
    brief_obj = plan.get("brief")
    if not isinstance(brief_obj, dict):
        errors.append(issue("PL-BRIEF", "brief", "brief block is missing"))
        return

    for key in ("premise_line", "pov"):
        val = brief_obj.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(issue("PL-BRIEF", f"brief.{key}", f"brief.{key} is missing or empty"))

    goals_obj = brief_obj.get("protagonist_goals")
    if not isinstance(goals_obj, dict):
        errors.append(issue("PL-BRIEF", "brief.protagonist_goals", "protagonist_goals is missing"))
    else:
        for key in ("external_goal", "internal_need"):
            val = goals_obj.get(key)
            if not isinstance(val, str) or not val.strip():
                errors.append(
                    issue("PL-BRIEF", f"brief.protagonist_goals.{key}", f"{key} is missing or empty")
                )

    stakes_obj = brief_obj.get("core_stakes")
    if not isinstance(stakes_obj, dict):
        errors.append(issue("PL-BRIEF", "brief.core_stakes", "core_stakes is missing"))
    else:
        ext_vals = stakes_obj.get("external")
        if not isinstance(ext_vals, list) or not any(isinstance(v, str) and v.strip() for v in ext_vals):
            errors.append(
                issue("PL-BRIEF", "brief.core_stakes.external", "core_stakes.external must be non-empty")
            )

    genre = brief_obj.get("genre")
    if not isinstance(genre, dict):
        errors.append(issue("PL-BRIEF", "brief.genre", "brief.genre is missing"))
    else:
        for axis in BRIEF_GENRE_AXES:
            val = genre.get(axis)
            if not isinstance(val, str) or not val.strip():
                errors.append(
                    issue("PL-BRIEF", f"brief.genre.{axis}", f"genre.{axis} is missing or empty")
                )


def _check_acts(
    plan: dict[str, Any],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> tuple[set[str], int]:
    acts = plan.get("acts")
    act_ids: set[str] = set()
    acts_beats_filled = 0

    if not isinstance(acts, list) or not acts:
        errors.append(issue("PL-ACT-BEATS", "acts", "acts[] must be a non-empty list"))
        return act_ids, acts_beats_filled

    for pos, act in enumerate(acts):
        if not isinstance(act, dict):
            errors.append(issue("PL-ACT-BEATS", f"acts[{pos}]", "act entry must be an object"))
            continue
        aid = str(act.get("id") or "").strip()
        scope = aid or f"acts[{pos}]"
        if not aid:
            errors.append(issue("PL-ACT-BEATS", scope, "act.id is missing or empty"))
        elif aid in act_ids:
            errors.append(issue("PL-ACT-BEATS", scope, f"duplicate act id '{aid}'"))
        else:
            act_ids.add(aid)

        if validate_beats(act.get("beats"), scope, "PL-ACT-BEATS", errors):
            acts_beats_filled += 1

        srange = act.get("scenes_range")
        if srange is not None and scene_idx:
            if not isinstance(srange, list) or len(srange) != 2:
                errors.append(issue("PL-ACT-BEATS", scope, "act.scenes_range must be a 2-element [start, end] list"))
            else:
                s_start, s_end = str(srange[0]), str(srange[1])
                if s_start not in scene_idx or s_end not in scene_idx:
                    errors.append(
                        issue("PL-ACT-BEATS", scope, f"act.scenes_range {srange} references unknown scene ID")
                    )
                elif scene_idx[s_start] > scene_idx[s_end]:
                    errors.append(
                        issue("PL-ACT-BEATS", scope, f"act.scenes_range {srange} is out of chronological order")
                    )

    return act_ids, acts_beats_filled


def _check_scenes(
    plan: dict[str, Any],
    act_ids: set[str],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> tuple[dict[str, int], dict[str, dict[str, Any]], int]:
    scenes = plan.get("scenes")
    scene_idx: dict[str, int] = {}
    scenes_map: dict[str, dict[str, Any]] = {}
    scenes_beats_filled = 0

    if not isinstance(scenes, list) or not scenes:
        errors.append(issue("PL-SCENES", "scenes", "scenes[] must be a non-empty list"))
        return scene_idx, scenes_map, scenes_beats_filled

    for pos, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            errors.append(issue("PL-SCENES", f"scenes[{pos}]", "scene entry must be an object"))
            continue
        sid = str(sc.get("id") or "").strip()
        scope = sid or f"scenes[{pos}]"
        if not sid or not re.fullmatch(r"S\d+", sid):
            errors.append(issue("PL-SCENES", scope, f"invalid or missing scene id '{sid}' (expected SNN)"))
        elif sid in scene_idx:
            errors.append(issue("PL-SCENES", scope, f"duplicate scene id '{sid}'"))
        else:
            scene_idx[sid] = pos
            scenes_map[sid] = sc

        act_ref = str(sc.get("act") or "").strip()
        if not act_ref or (act_ids and act_ref not in act_ids):
            errors.append(issue("PL-SCENES", scope, f"scene.act '{act_ref}' does not match any act in acts[]"))

        ext = sc.get("ext")
        intv = sc.get("int")
        ext_ok = isinstance(ext, list) and len(ext) == 2 and all(v in VALID_SHIFTS for v in ext)
        int_ok = isinstance(intv, list) and len(intv) == 2 and all(v in VALID_SHIFTS for v in intv)
        if not ext_ok:
            errors.append(issue("PL-SCENES", scope, f"invalid ext shift {ext!r}; expected 2 items in {sorted(VALID_SHIFTS)}"))
        if not int_ok:
            errors.append(issue("PL-SCENES", scope, f"invalid int shift {intv!r}; expected 2 items in {sorted(VALID_SHIFTS)}"))
        if ext_ok and int_ok and ext[0] == ext[1] and intv[0] == intv[1]:
            warnings.append(issue("PL-SCENES", scope, f"scene has no stakes shift (ext={ext}, int={intv})"))

        brief_obj = sc.get("beats")
        if brief_obj is not None:
            if validate_beats(brief_obj, scope, "PL-SCENES", errors):
                scenes_beats_filled += 1

    return scene_idx, scenes_map, scenes_beats_filled


def _avatar_matches(avatar: str, name: str, token: str) -> bool:
    av = avatar.strip()
    if not av:
        return False
    if name and av.lower() == name.lower():
        return True
    if token and re.search(rf"\b{re.escape(token)}\b", av, re.IGNORECASE):
        return True
    return False


def _check_antagonist(
    plan: dict[str, Any],
    pack: dict[str, Any],
    scenes: list[dict[str, Any]],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> None:
    if not pack.get("antagonist_gate", True):
        return

    ant = ctx.antagonist_block(plan, pack)
    if not ant:
        errors.append(issue("PL-ANTAGONIST", "antagonist", "antagonist block is missing"))
        return

    name = str(ant.get("name") or "").strip()
    token = str(ant.get("token") or "").strip()
    if not name or not token:
        errors.append(issue("PL-ANTAGONIST", "antagonist", "antagonist.name and antagonist.token must be non-empty"))
        return

    if not scenes:
        return

    by_scene = ant.get("on_page_by_scene")
    if by_scene is not None:
        by_scene_str = str(by_scene).strip()
        if by_scene_str not in scene_idx:
            errors.append(
                issue(
                    "PL-ANTAGONIST",
                    "antagonist.on_page_by_scene",
                    f"on_page_by_scene '{by_scene_str}' does not exist in scenes[]",
                )
            )
            return
        deadline_idx = scene_idx[by_scene_str]
        deadline_label = by_scene_str
    else:
        pct = ant.get("on_page_by_pct")
        if not isinstance(pct, (int, float)):
            pct = pack.get("antagonist_on_page_by_pct_default", 0.3)
        target_count = max(1, math.ceil(len(scenes) * float(pct)))
        deadline_idx = min(len(scenes) - 1, target_count - 1)
        deadline_label = str(scenes[deadline_idx].get("id") or f"scene #{deadline_idx + 1}")

    appeared = any(
        _avatar_matches(str(av), name, token)
        for sc in scenes[: deadline_idx + 1]
        for av in (sc.get("avatars") or [])
    )
    if not appeared:
        errors.append(
            issue(
                "PL-ANTAGONIST",
                "antagonist",
                f"antagonist '{name}' ({token}) does not appear in avatars by {deadline_label}",
            )
        )


def _check_clock(
    plan: dict[str, Any],
    pack: dict[str, Any],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> None:
    clk = plan.get("clock")
    clock_present = isinstance(clk, dict) and bool(clk)
    if pack.get("clock_required", False) and not clock_present:
        errors.append(issue("PL-CLOCK", "clock", "clock is required by genre pack but missing or empty"))
        return
    if not clock_present:
        return

    if pack.get("clock_required", False):
        for key in ("type", "intro_scene", "expires_scene"):
            val = clk.get(key)
            if not isinstance(val, str) or not val.strip():
                errors.append(issue("PL-CLOCK", f"clock.{key}", f"clock.{key} is required and cannot be empty"))

    intro = str(clk.get("intro_scene") or "").strip()
    expires = str(clk.get("expires_scene") or "").strip()
    if intro and intro not in scene_idx:
        errors.append(issue("PL-CLOCK", "clock.intro_scene", f"clock.intro_scene '{intro}' not found in scenes[]"))
    if expires and expires not in scene_idx:
        errors.append(issue("PL-CLOCK", "clock.expires_scene", f"clock.expires_scene '{expires}' not found in scenes[]"))
    if intro in scene_idx and expires in scene_idx and scene_idx[intro] >= scene_idx[expires]:
        errors.append(
            issue(
                "PL-CLOCK",
                "clock",
                f"clock window invalid: intro_scene '{intro}' must precede expires_scene '{expires}'",
            )
        )


def _check_deaths(
    plan: dict[str, Any],
    pack: dict[str, Any],
    errors: list[dict[str, str]],
) -> None:
    expected = pack.get("deaths_expected")
    flag = plan.get("deaths_offpage")
    if expected == "offpage" and flag is False:
        errors.append(
            issue("PL-DEATHS", "deaths_offpage", "genre pack requires offpage deaths, but deaths_offpage is false")
        )
    elif expected == "none" and flag is True:
        errors.append(
            issue("PL-DEATHS", "deaths_offpage", "genre pack expects no deaths, but deaths_offpage is true")
        )


def _check_stakes(
    plan: dict[str, Any],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> None:
    ps = plan.get("personal_stakes")
    if not isinstance(ps, dict) or not ps:
        return

    cod = ps.get("cost_of_delay_intro_scene")
    if not isinstance(cod, str) or not cod.strip():
        errors.append(
            issue(
                "PL-STAKES",
                "personal_stakes.cost_of_delay_intro_scene",
                "personal_stakes.cost_of_delay_intro_scene is missing",
            )
        )
    elif cod not in scene_idx:
        errors.append(
            issue(
                "PL-STAKES",
                "personal_stakes.cost_of_delay_intro_scene",
                f"cost_of_delay_intro_scene '{cod}' not found in scenes[]",
            )
        )

    for key, val in ps.items():
        if key == "cost_of_delay_intro_scene":
            continue
        if isinstance(val, list):
            for sid in val:
                if str(sid) not in scene_idx:
                    errors.append(
                        issue("PL-STAKES", f"personal_stakes.{key}", f"cited scene '{sid}' not found in scenes[]")
                    )
        elif isinstance(val, str) and re.fullmatch(r"S\d+", val) and val not in scene_idx:
            errors.append(
                issue("PL-STAKES", f"personal_stakes.{key}", f"cited scene '{val}' not found in scenes[]")
            )


def _check_milestones(
    plan: dict[str, Any],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> None:
    milestones_list = plan.get("genre_milestones")
    if not isinstance(milestones_list, list):
        errors.append(issue("PL-MILESTONES", "genre_milestones", "genre_milestones must be a list"))
        return

    milestone_ids: set[str] = set()
    for pos, ms in enumerate(milestones_list):
        if not isinstance(ms, dict):
            errors.append(issue("PL-MILESTONES", f"genre_milestones[{pos}]", "milestone must be an object"))
            continue
        mid = str(ms.get("id") or "").strip()
        scope = mid or f"genre_milestones[{pos}]"
        if not mid:
            errors.append(issue("PL-MILESTONES", scope, "genre milestone id is missing"))
        else:
            milestone_ids.add(mid)
        if ms.get("axis") not in {"external", "internal"}:
            errors.append(issue("PL-MILESTONES", scope, f"invalid axis '{ms.get('axis')}'"))
        sids = milestone_scene_ids(ms)
        if not sids:
            errors.append(issue("PL-MILESTONES", scope, "milestone references no scene_id/scene_ids"))
        for sid in sids:
            if sid not in scene_idx:
                errors.append(issue("PL-MILESTONES", scope, f"referenced scene '{sid}' not found in scenes[]"))

    ext_expectations = ((plan.get("genre_expectations") or {}).get("external")) or []
    for conv in ext_expectations:
        if conv not in milestone_ids:
            errors.append(
                issue(
                    "PL-MILESTONES",
                    f"genre_expectations.external.{conv}",
                    f"external expectation '{conv}' is not covered by genre_milestones",
                )
            )


def _check_clues(
    plan: dict[str, Any],
    pack: dict[str, Any],
    scene_idx: dict[str, int],
    scenes_map: dict[str, dict[str, Any]],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    clues = plan.get("clues")
    if not isinstance(clues, list):
        errors.append(issue("PL-CLUES", "clues", "clues must be a list"))
        return

    valid_kinds = set(pack.get("clue_kinds") or [])
    for pos, clue in enumerate(clues):
        if not isinstance(clue, dict):
            errors.append(issue("PL-CLUES", f"clues[{pos}]", "clue entry must be an object"))
            continue
        cid = str(clue.get("id") or "").strip()
        scope = cid or f"clues[{pos}]"
        if not cid:
            errors.append(issue("PL-CLUES", scope, "clue.id is missing"))
        kind = str(clue.get("kind") or "").strip()
        if valid_kinds and kind not in valid_kinds:
            errors.append(
                issue("PL-CLUES", scope, f"clue kind '{kind}' is not in pack clue_kinds {sorted(valid_kinds)}")
            )

        intro = str(clue.get("intro_scene") or "").strip()
        pays = str(clue.get("pays_scene") or "").strip()
        if intro not in scene_idx:
            errors.append(issue("PL-CLUES", scope, f"intro_scene '{intro}' not found in scenes[]"))
        if pays not in scene_idx:
            errors.append(issue("PL-CLUES", scope, f"pays_scene '{pays}' not found in scenes[]"))

        if intro in scene_idx and pays in scene_idx:
            if scene_idx[intro] >= scene_idx[pays]:
                errors.append(
                    issue(
                        "PL-CLUES",
                        scope,
                        f"clue window invalid: intro_scene '{intro}' must precede pays_scene '{pays}'",
                    )
                )
            if kind not in NON_REVEAL_CLUE_KINDS and cid:
                intro_out = set(scenes_map[intro].get("clues_out") or [])
                pays_in = set(scenes_map[pays].get("clues_in") or [])
                if cid not in intro_out:
                    warnings.append(
                        issue(
                            "PL-CLUES",
                            scope,
                            f"non-setup/non-herring clue '{cid}' missing from {intro}.clues_out",
                        )
                    )
                if cid not in pays_in:
                    warnings.append(
                        issue(
                            "PL-CLUES",
                            scope,
                            f"non-setup/non-herring clue '{cid}' missing from {pays}.clues_in",
                        )
                    )


def _check_chapters(
    plan: dict[str, Any],
    scene_idx: dict[str, int],
    errors: list[dict[str, str]],
) -> list[dict[str, Any]]:
    chapters = plan.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        errors.append(issue("PL-CHAPTERS", "chapters", "chapters[] must be a non-empty list"))
        return []

    seen_numbers: list[int] = []
    assigned_counts: dict[str, int] = {sid: 0 for sid in scene_idx}
    valid_chapters: list[dict[str, Any]] = []

    for pos, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            errors.append(issue("PL-CHAPTERS", f"chapters[{pos}]", "chapter entry must be an object"))
            continue
        num = ch.get("number")
        scope = f"ch{num}" if isinstance(num, int) else f"chapters[{pos}]"
        if not isinstance(num, int) or isinstance(num, bool) or num < 1:
            errors.append(issue("PL-CHAPTERS", scope, f"invalid chapter number {num!r}"))
        else:
            seen_numbers.append(num)

        ch_scenes = ch.get("scenes")
        if not isinstance(ch_scenes, list) or not ch_scenes:
            errors.append(issue("PL-CHAPTERS", scope, "chapter.scenes must be a non-empty list"))
            continue

        for sid in ch_scenes:
            sid_str = str(sid)
            if sid_str not in scene_idx:
                errors.append(issue("PL-CHAPTERS", scope, f"chapter references unknown scene '{sid_str}'"))
            else:
                assigned_counts[sid_str] += 1
        valid_chapters.append(ch)

    expected_numbers = list(range(1, len(chapters) + 1))
    if seen_numbers != expected_numbers:
        errors.append(
            issue(
                "PL-CHAPTERS",
                "chapters",
                f"chapter numbers {seen_numbers} must be sequential starting at 1 ({expected_numbers})",
            )
        )

    for sid, count in assigned_counts.items():
        if count == 0:
            errors.append(issue("PL-CHAPTERS", sid, f"scene '{sid}' is not assigned to any chapter"))
        elif count > 1:
            errors.append(issue("PL-CHAPTERS", sid, f"scene '{sid}' is assigned to {count} chapters (must be 1)"))

    return valid_chapters


def _check_threads_and_braid(
    chapters: list[dict[str, Any]],
    scenes_map: dict[str, dict[str, Any]],
    canon: dict[str, Any],
    pack: dict[str, Any],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> float | None:
    gate = pack.get("threads_gate", "minimal")
    if gate == "off":
        return None

    declared_raw = canon.get("subplot_threads")
    declared_keys: set[str] = set()
    if isinstance(declared_raw, dict):
        declared_keys = {str(k) for k in declared_raw}
    elif isinstance(declared_raw, list):
        for item in declared_raw:
            if isinstance(item, dict) and item.get("key"):
                declared_keys.add(str(item["key"]))
            elif isinstance(item, str) and item:
                declared_keys.add(item)

    used_keys: set[str] = set()
    scene_keys_by_id: dict[str, list[str]] = {}
    for sid, sc in scenes_map.items():
        keys = scene_thread_keys(sc, canon)
        scene_keys_by_id[sid] = keys
        used_keys.update(keys)

    braided = 0
    if chapters:
        for ch in chapters:
            distinct: set[str] = set()
            for sid in ch.get("scenes") or []:
                distinct.update(scene_keys_by_id.get(str(sid), []))
            waived = isinstance(ch.get("density_waiver"), str) and bool(ch["density_waiver"].strip())
            if len(distinct) >= 2 or waived:
                braided += 1
        ratio = braided / len(chapters)
    else:
        ratio = 0.0

    min_ratio = float(pack.get("braid_min_chapter_ratio", 0.5))
    threads_active = bool(used_keys or declared_keys)

    if chapters and ratio < min_ratio:
        msg = (
            f"braid density {braided}/{len(chapters)} ({ratio:.2f}) is below "
            f"pack threshold {min_ratio:.2f}"
        )
        if threads_active:
            errors.append(issue("PL-BRAID-DENSITY", "chapters", msg))
        elif gate == "full":
            warnings.append(issue("PL-BRAID-DENSITY", "chapters", msg + " (no subplot threads declared yet)"))

    if gate == "full" and declared_keys:
        for key in sorted(declared_keys - used_keys):
            errors.append(
                issue("PL-THREADS", f"thread:{key}", f"canon subplot_thread '{key}' never appears in any scene")
            )
        for key in sorted(used_keys - declared_keys):
            warnings.append(
                issue("PL-THREADS", f"thread:{key}", f"scene thread '{key}' is not declared in canon.subplot_threads")
            )

    return round(ratio, 4)


def _check_internal_arc(
    scenes: list[dict[str, Any]],
    pack: dict[str, Any],
    warnings: list[dict[str, str]],
) -> None:
    expected = pack.get("internal_arc_end")
    if expected is None or not scenes:
        return
    final_scene = scenes[-1]
    intv = final_scene.get("int")
    if not isinstance(intv, list) or len(intv) != 2:
        return
    end_val = str(intv[1])
    if expected == "+":
        ok = end_val in {"+", "++"}
    elif expected == "-":
        ok = end_val in {"-", "--"}
    else:
        ok = end_val == expected
    if not ok:
        sid = str(final_scene.get("id") or "final")
        warnings.append(
            issue(
                "PL-INTARC",
                sid,
                f"final scene internal shift ends on '{end_val}' instead of expected '{expected}' family",
            )
        )


def lint_book(book_root: str | Path) -> dict[str, Any]:
    """Run all Story Plan v2 structural checks for a book directory."""
    context = ctx.load_context(book_root)
    plan = context["plan"]
    canon = context["canon"]
    pack = context["pack"]
    book_dir = context["book_dir"]

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if not plan:
        errors.append(issue("PL-PLAN", str(book_dir), "story-plan.json is missing or empty"))
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": {}}

    if plan.get("schema_version") != 2:
        errors.append(
            issue(
                "PL-PLAN",
                "schema_version",
                f"expected schema_version == 2, got {plan.get('schema_version')!r}",
            )
        )

    _check_brief(plan, errors)
    raw_acts = plan.get("acts") if isinstance(plan.get("acts"), list) else []
    declared_act_ids = {str(a.get("id")) for a in raw_acts if isinstance(a, dict) and a.get("id")}
    raw_scenes = plan.get("scenes") if isinstance(plan.get("scenes"), list) else []

    scene_idx, scenes_map, scenes_beats_filled = _check_scenes(plan, declared_act_ids, errors, warnings)
    _, acts_beats_filled = _check_acts(plan, scene_idx, errors)
    _check_antagonist(plan, pack, [s for s in raw_scenes if isinstance(s, dict)], scene_idx, errors)
    _check_clock(plan, pack, scene_idx, errors)
    _check_deaths(plan, pack, errors)
    _check_stakes(plan, scene_idx, errors)
    _check_milestones(plan, scene_idx, errors)
    _check_clues(plan, pack, scene_idx, scenes_map, errors, warnings)
    valid_chapters = _check_chapters(plan, scene_idx, errors)
    braid_ratio = _check_threads_and_braid(valid_chapters, scenes_map, canon, pack, errors, warnings)
    _check_internal_arc([s for s in raw_scenes if isinstance(s, dict)], pack, warnings)

    stats: dict[str, Any] = {
        "book_id": plan.get("book_id") or book_dir.name,
        "genre_pack": pack.get("slug", "default"),
        "acts_total": len(raw_acts),
        "acts_beats_filled": acts_beats_filled,
        "scenes_total": len(raw_scenes),
        "scenes_beats_filled": scenes_beats_filled,
        "chapters_total": len(plan.get("chapters") or []),
        "clues_total": len(plan.get("clues") or []),
        "genre_milestones_total": len(plan.get("genre_milestones") or []),
        "braid_ratio": braid_ratio,
    }

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def format_report(report: dict[str, Any]) -> str:
    """Format a lint_book report dict into a concise human-readable report."""
    stats = report.get("stats") or {}
    errors = report.get("errors") or []
    warnings = report.get("warnings") or []
    status = "VALID" if report.get("ok") else f"INVALID ({len(errors)} error(s))"

    lines = [
        f"=== Story Plan v2 Lint: {stats.get('book_id', '?')} [{status}] ===",
        (
            f"  pack: {stats.get('genre_pack', 'default')} | "
            f"acts Beats: {stats.get('acts_beats_filled', 0)}/{stats.get('acts_total', 0)} | "
            f"scenes Beats: {stats.get('scenes_beats_filled', 0)}/{stats.get('scenes_total', 0)} | "
            f"chapters: {stats.get('chapters_total', 0)} | clues: {stats.get('clues_total', 0)}"
        ),
    ]
    if stats.get("braid_ratio") is not None:
        lines.append(f"  braid ratio: {stats['braid_ratio']:.2f}")

    for err in errors:
        lines.append(f"  ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in warnings:
        lines.append(f"  WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    return "\n".join(lines)
