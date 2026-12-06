"""Clean v1 chapter-keyed Story Plan to v2 scene-first Story Plan migrator."""

from __future__ import annotations

import copy
import re
import shutil
from pathlib import Path
from typing import Any

from ._common import VALID_DILEMMA, VALID_SHIFTS, VALID_TURN, read_json, write_json

DEFAULT_GENRE_META = {
    "primary_genre": "Mystery",
    "internal_arc": "Character Arc > Trust Restored",
    "timespan": "Single season",
    "setting_realism": "Grounded contemporary",
    "prose_style": "Direct",
    "narrative_structure": "Three-act",
}


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "scene"


def _parse_act_range(value: Any) -> tuple[int, int] | None:
    if isinstance(value, (list, tuple)) and value:
        nums = [int(v) for v in value if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit())]
        if len(nums) >= 2:
            return nums[0], nums[1]
        if len(nums) == 1:
            return nums[0], nums[0]
    if isinstance(value, int) and not isinstance(value, bool):
        return value, value
    if isinstance(value, str):
        m = re.match(r"^\s*(\d+)\s*[-–]\s*(\d+)\s*$", value)
        if m:
            return int(m.group(1)), int(m.group(2))
        if value.strip().isdigit():
            n = int(value.strip())
            return n, n
    return None


def _normalize_beats(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not raw:
        return None
    inc = str(raw.get("inciting") or "").strip()
    comp = str(raw.get("complication") or "").strip()
    climax = str(raw.get("climax") or "").strip()
    res = str(raw.get("resolution") or "").strip()
    turn_obj = raw.get("turn")
    dilemma_obj = raw.get("dilemma")
    if not (inc and comp and climax and res and isinstance(turn_obj, dict) and isinstance(dilemma_obj, dict)):
        return None
    turn_type = turn_obj.get("type") if turn_obj.get("type") in VALID_TURN else "action"
    turn_what = str(turn_obj.get("what") or "").strip()
    dilemma_type = dilemma_obj.get("type") if dilemma_obj.get("type") in VALID_DILEMMA else "hard-choice"
    dilemma_q = str(dilemma_obj.get("q") or "").strip()
    if not (turn_what and dilemma_q):
        return None
    return {
        "inciting": inc,
        "complication": comp,
        "turn": {"type": turn_type, "what": turn_what},
        "dilemma": {"type": dilemma_type, "q": dilemma_q},
        "climax": climax,
        "resolution": res,
    }


def _normalize_shift(val: Any, default: list[str]) -> list[str]:
    if isinstance(val, (list, tuple)) and len(val) == 2:
        a, b = str(val[0]), str(val[1])
        if a in VALID_SHIFTS and b in VALID_SHIFTS:
            return [a, b]
    return list(default)


def _derive_act_beats(act_name: str, act_scenes: list[dict[str, Any]], three_act_val: Any) -> dict[str, Any]:
    if isinstance(three_act_val, dict):
        norm = _normalize_beats(three_act_val)
        if norm is not None:
            return norm

    first = act_scenes[0] if act_scenes else {}
    last = act_scenes[-1] if act_scenes else {}
    first_beats = first.get("beats") if isinstance(first.get("beats"), dict) else {}
    last_beats = last.get("beats") if isinstance(last.get("beats"), dict) else {}

    summary = three_act_val.strip() if isinstance(three_act_val, str) and three_act_val.strip() else ""
    inciting = first_beats.get("inciting") or first.get("event") or summary or f"{act_name} opens"
    comp = first_beats.get("complication") or f"{act_name} complications escalate"

    turn_raw = last_beats.get("turn") if isinstance(last_beats.get("turn"), dict) else {}
    turn_type = turn_raw.get("type") if turn_raw.get("type") in VALID_TURN else "revelation"
    turn_what = turn_raw.get("what") or last.get("event") or f"{act_name} key turn"

    dilemma_raw = last_beats.get("dilemma") if isinstance(last_beats.get("dilemma"), dict) else {}
    dilemma_type = dilemma_raw.get("type") if dilemma_raw.get("type") in VALID_DILEMMA else "hard-choice"
    dilemma_q = dilemma_raw.get("q") or f"How should the protagonist respond at the end of {act_name}?"

    climax = last_beats.get("climax") or last.get("event") or summary or f"{act_name} climax"
    resolution = last_beats.get("resolution") or f"{act_name} resolves into the next movement"

    return {
        "inciting": str(inciting),
        "complication": str(comp),
        "turn": {"type": turn_type, "what": str(turn_what)},
        "dilemma": {"type": dilemma_type, "q": str(dilemma_q)},
        "climax": str(climax),
        "resolution": str(resolution),
    }


def _find_v1_chapter_files(folder_dir: Path) -> dict[int, Path]:
    out: dict[int, Path] = {}
    if not folder_dir.is_dir():
        return out
    for p in sorted(folder_dir.glob("[0-9][0-9]*-*.md")):
        m = re.match(r"^(\d+)-", p.name)
        if m:
            out.setdefault(int(m.group(1)), p)
    return out


def _remap_chapter_keyed_map(raw: Any, ch_to_first: dict[int, str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in raw.items():
        ks = str(k)
        if ks.isdigit() and int(ks) in ch_to_first:
            out[ch_to_first[int(ks)]] = copy.deepcopy(v)
        else:
            out[ks] = copy.deepcopy(v)
    return out


def migrate_v1_to_v2(
    source_book_dir: str | Path,
    out_dir: str | Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Migrate a v1 chapter-keyed book directory into a clean v2 scene-first book directory."""
    src = Path(source_book_dir).resolve()
    dst = Path(out_dir).resolve()

    if not (src / "story-plan.json").is_file():
        raise FileNotFoundError(f"Source v1 story-plan.json not found in {src}")

    if dst.exists():
        if not overwrite and any(dst.iterdir()):
            raise FileExistsError(f"Destination directory '{dst}' already exists and is non-empty")
    dst.mkdir(parents=True, exist_ok=True)
    for sub in ("working-copy", "manuscript", "story", "process", "exports"):
        (dst / sub).mkdir(parents=True, exist_ok=True)

    v1 = read_json(src / "story-plan.json")
    v1_scenes = list(v1.get("scenes") or [])
    if not v1_scenes:
        raise ValueError("Source v1 story-plan.json has no scenes[] to migrate")

    wc_v1_files = _find_v1_chapter_files(src / "working-copy")
    ms_v1_files = _find_v1_chapter_files(src / "manuscript")

    # Determine chapter -> act mapping from brief.three_act
    brief_v1 = copy.deepcopy(v1.get("brief") or {})
    three_act = brief_v1.pop("three_act", {}) if isinstance(brief_v1.get("three_act"), dict) else {}
    act_ranges = {
        "A1": _parse_act_range(three_act.get("act_1")),
        "A2": _parse_act_range(three_act.get("act_2")),
        "A3": _parse_act_range(three_act.get("act_3")),
    }

    def _act_for_ch(ch_num: int, idx: int, total: int) -> str:
        for aid in ("A1", "A2", "A3"):
            rng = act_ranges.get(aid)
            if rng and rng[0] <= ch_num <= rng[1]:
                return aid
        # Fallback: split cleanly across A1, A2, A3
        if total <= 1:
            return "A1"
        if total == 2:
            return "A1" if idx == 0 else "A3"
        ratio = idx / total
        if ratio < 1 / 3:
            return "A1"
        if ratio < 2 / 3:
            return "A2"
        return "A3"

    # Sort scenes by original chapter number preserving input order within same chapter
    indexed_v1 = list(enumerate(v1_scenes))
    indexed_v1.sort(key=lambda pair: (int(pair[1].get("ch") or (pair[0] + 1)), pair[0]))

    ch_to_scenes: dict[int, list[str]] = {}
    ch_to_first: dict[int, str] = {}
    v2_scenes: list[dict[str, Any]] = []
    v2_scenes_by_id: dict[str, dict[str, Any]] = {}

    default_pov = str(brief_v1.get("pov") or "Narrator")
    total_scenes = len(indexed_v1)

    for seq_idx, (_, sc) in enumerate(indexed_v1):
        num = seq_idx + 1
        sid = f"S{num:02d}"
        ch_num = int(sc.get("ch") or num)
        ch_to_scenes.setdefault(ch_num, []).append(sid)
        ch_to_first.setdefault(ch_num, sid)

        title = str(sc.get("title") or sc.get("scene") or f"Scene {num}").strip()
        slug = str(sc.get("slug") or "").strip()
        if not slug and ch_num in wc_v1_files:
            # Extract slug from NN-slug.md
            m = re.match(r"^\d+-(.+)\.md$", wc_v1_files[ch_num].name)
            if m:
                slug = m.group(1)
        if not slug:
            slug = _slugify(title)

        day_raw = sc.get("day")
        if isinstance(day_raw, int) and not isinstance(day_raw, bool):
            day_str = f"Day {day_raw}"
        elif isinstance(day_raw, str) and day_raw.strip():
            day_str = day_raw.strip()
        else:
            day_str = f"Day {ch_num}"

        status = sc.get("status")
        if status not in {"planned", "drafted", "locked"}:
            if ch_num in ms_v1_files:
                status = "locked"
            elif ch_num in wc_v1_files:
                status = "drafted"
            else:
                status = "planned"

        threads_norm: list[dict[str, Any]] = []
        for t in sc.get("threads") or []:
            if isinstance(t, dict) and (t.get("key") or t.get("thread")):
                threads_norm.append(
                    {
                        "key": str(t.get("key") or t.get("thread")),
                        **({"beat": str(t["beat"])} if t.get("beat") else {}),
                        **({"rest": str(t["rest"])} if t.get("rest") else {}),
                    }
                )
            elif isinstance(t, str) and t.strip():
                threads_norm.append({"key": t.strip()})

        v2_sc: dict[str, Any] = {
            "id": sid,
            "slug": slug,
            "title": title,
            "act": _act_for_ch(ch_num, seq_idx, total_scenes),
            "pov": str(sc.get("pov") or default_pov),
            "location": str(sc.get("location") or "Unspecified"),
            "day": day_str,
            "time": str(sc.get("time") or ""),
            "duration": str(sc.get("duration") or ""),
            "avatars": [str(a) for a in (sc.get("avatars") or [])],
            "mentioned_only": [str(a) for a in (sc.get("mentioned_only") or [])],
            "event": str(sc.get("event") or sc.get("scene") or title),
            "ext": _normalize_shift(sc.get("ext"), ["-", "+"]),
            "int": _normalize_shift(sc.get("int"), ["-", "+"]),
            "beats": _normalize_beats(sc.get("beats")),
            "clues_in": [str(c) for c in (sc.get("clues_in") or [])],
            "clues_out": [str(c) for c in (sc.get("clues_out") or [])],
            "threads": threads_norm,
            "rules": [str(r) for r in (sc.get("rules") or [])],
            "status": status,
        }
        v2_scenes.append(v2_sc)
        v2_scenes_by_id[sid] = v2_sc

    # Build acts[] covering all acts referenced by scenes (and preserving A1..A3)
    act_defs = [
        ("A1", "Act I — Setup", "act_1"),
        ("A2", "Act II — Escalation", "act_2"),
        ("A3", "Act III — Resolution", "act_3"),
    ]
    used_acts = {s["act"] for s in v2_scenes}
    v2_acts: list[dict[str, Any]] = []
    for aid, aname, ta_key in act_defs:
        act_scenes = [s for s in v2_scenes if s["act"] == aid]
        if not act_scenes and aid not in used_acts and len(v2_scenes) < 3:
            continue
        act_obj: dict[str, Any] = {
            "id": aid,
            "name": aname,
            "beats": _derive_act_beats(aname, act_scenes, three_act.get(ta_key)),
        }
        if act_scenes:
            act_obj["scenes_range"] = [act_scenes[0]["id"], act_scenes[-1]["id"]]
        v2_acts.append(act_obj)

    # Normalize brief
    genre_v1 = brief_v1.get("genre") if isinstance(brief_v1.get("genre"), dict) else {}
    genre_v2 = {k: (str(genre_v1.get(k) or "").strip() or DEFAULT_GENRE_META[k]) for k in DEFAULT_GENRE_META}
    goals_v1 = brief_v1.get("protagonist_goals") if isinstance(brief_v1.get("protagonist_goals"), dict) else {}
    stakes_v1 = brief_v1.get("core_stakes") if isinstance(brief_v1.get("core_stakes"), dict) else {}
    ext_stakes = [str(v) for v in (stakes_v1.get("external") or []) if str(v).strip()] or ["Justice", "Injustice"]
    int_stakes = [str(v) for v in (stakes_v1.get("internal") or []) if str(v).strip()] or ["Trust", "Fear"]

    brief_v2 = {
        "genre": genre_v2,
        "pov": default_pov,
        "protagonist_goals": {
            "external_goal": str(goals_v1.get("external_goal") or "Resolve the central problem"),
            "internal_need": str(goals_v1.get("internal_need") or "Embrace internal change"),
        },
        "core_stakes": {"external": ext_stakes, "internal": int_stakes},
        "premise_line": str(brief_v1.get("premise_line") or "Truth emerges through persistence."),
    }

    # Normalize antagonist (support legacy `killer` key too)
    ant_raw = copy.deepcopy(v1.get("antagonist") or v1.get("killer") or {})
    if not isinstance(ant_raw, dict):
        ant_raw = {}
    ant_v2: dict[str, Any] = {
        "name": str(ant_raw.get("name") or ""),
        "token": str(ant_raw.get("token") or ""),
        "role": str(ant_raw.get("role") or "antagonist"),
    }
    if isinstance(ant_raw.get("on_page_by"), int) and ant_raw["on_page_by"] in ch_to_first:
        ant_v2["on_page_by_scene"] = ch_to_first[ant_raw["on_page_by"]]
    elif ant_raw.get("on_page_by_scene"):
        ant_v2["on_page_by_scene"] = str(ant_raw["on_page_by_scene"])
    if isinstance(ant_raw.get("on_page_by_pct"), (int, float)):
        ant_v2["on_page_by_pct"] = float(ant_raw["on_page_by_pct"])

    # Normalize clock
    clock_v2: dict[str, Any] = {}
    clk_raw = v1.get("clock")
    if isinstance(clk_raw, dict) and clk_raw:
        clock_v2 = {
            k: v
            for k, v in clk_raw.items()
            if k not in {"intro_ch", "expires_ch", "soft_secondary"}
        }
        if isinstance(clk_raw.get("intro_ch"), int) and clk_raw["intro_ch"] in ch_to_first:
            clock_v2["intro_scene"] = ch_to_first[clk_raw["intro_ch"]]
        if isinstance(clk_raw.get("expires_ch"), int) and clk_raw["expires_ch"] in ch_to_scenes:
            clock_v2["expires_scene"] = ch_to_scenes[clk_raw["expires_ch"]][-1]
        ss = clk_raw.get("soft_secondary")
        if isinstance(ss, bool):
            clock_v2["soft_secondary"] = ss
        elif isinstance(ss, dict):
            clock_v2["soft_secondary"] = True
            sec = {k: v for k, v in ss.items() if k not in {"intro_ch", "expires_ch"}}
            if isinstance(ss.get("intro_ch"), int) and ss["intro_ch"] in ch_to_first:
                sec["intro_scene"] = ch_to_first[ss["intro_ch"]]
            if isinstance(ss.get("expires_ch"), int) and ss["expires_ch"] in ch_to_scenes:
                sec["expires_scene"] = ch_to_scenes[ss["expires_ch"]][-1]
            clock_v2["anchor"] = (
                f"{clock_v2.get('anchor', '')}; secondary: {sec.get('type', '')}"
            ).strip("; ")

    # Normalize personal_stakes
    stakes_v2: dict[str, Any] = {}
    ps_raw = v1.get("personal_stakes")
    if isinstance(ps_raw, dict) and ps_raw:
        for k, val in ps_raw.items():
            if k == "cost_of_delay_intro_ch" and isinstance(val, int) and val in ch_to_first:
                stakes_v2["cost_of_delay_intro_scene"] = ch_to_first[val]
            elif isinstance(val, list):
                stakes_v2[k] = [ch_to_first[int(x)] if isinstance(x, int) and x in ch_to_first else str(x) for x in val]
            else:
                stakes_v2[k] = val

    # Normalize clues & clue_in/clue_out direction
    clues_v2: list[dict[str, Any]] = []
    for clue in v1.get("clues") or []:
        if not isinstance(clue, dict):
            continue
        cid = str(clue.get("id") or "")
        intro_sid = clue.get("intro_scene")
        if not intro_sid and isinstance(clue.get("intro_ch"), int) and clue["intro_ch"] in ch_to_first:
            intro_sid = ch_to_first[clue["intro_ch"]]
        pays_sid = clue.get("pays_scene")
        if not pays_sid and isinstance(clue.get("pays_ch"), int) and clue["pays_ch"] in ch_to_scenes:
            pays_sid = ch_to_scenes[clue["pays_ch"]][-1]

        c_obj: dict[str, Any] = {
            "id": cid,
            "kind": str(clue.get("kind") or "setup"),
            "intro_scene": str(intro_sid or v2_scenes[0]["id"]),
            "pays_scene": str(pays_sid or v2_scenes[-1]["id"]),
        }
        if clue.get("anchor"):
            c_obj["anchor"] = str(clue["anchor"])
        if isinstance(clue.get("delivery"), dict):
            c_obj["delivery"] = _remap_chapter_keyed_map(clue["delivery"], ch_to_first)
        clues_v2.append(c_obj)

        # Normalize v1 (clues_in=plant, clues_out=payoff) -> v2 (clues_out=plant, clues_in=payoff)
        i_sc = v2_scenes_by_id.get(c_obj["intro_scene"])
        p_sc = v2_scenes_by_id.get(c_obj["pays_scene"])
        if i_sc is not None and cid:
            if cid in i_sc["clues_in"] and c_obj["intro_scene"] != c_obj["pays_scene"]:
                i_sc["clues_in"].remove(cid)
            if cid not in i_sc["clues_out"]:
                i_sc["clues_out"].append(cid)
        if p_sc is not None and cid:
            if cid in p_sc["clues_out"] and c_obj["intro_scene"] != c_obj["pays_scene"]:
                p_sc["clues_out"].remove(cid)
            if cid not in p_sc["clues_in"]:
                p_sc["clues_in"].append(cid)

    # Normalize genre_milestones
    milestones_v2: list[dict[str, Any]] = []
    for ms in v1.get("genre_milestones") or []:
        if not isinstance(ms, dict):
            continue
        m_obj = {k: v for k, v in ms.items() if k not in {"ch", "chs", "chapter", "chapters"}}
        ch_single = ms.get("ch") if "ch" in ms else ms.get("chapter")
        ch_multi = ms.get("chs") if "chs" in ms else ms.get("chapters")
        if isinstance(ch_single, int) and ch_single in ch_to_first:
            m_obj["scene_id"] = ch_to_first[ch_single]
        if isinstance(ch_multi, list):
            mapped = [ch_to_first[int(c)] for c in ch_multi if isinstance(c, int) and int(c) in ch_to_first]
            if mapped:
                m_obj["scene_ids"] = mapped
        milestones_v2.append(m_obj)

    # Build sequential chapters[]
    v1_chapter_titles: dict[int, str] = {}
    for ch_meta in v1.get("chapters") or []:
        if isinstance(ch_meta, dict) and isinstance(ch_meta.get("number"), int):
            v1_chapter_titles[ch_meta["number"]] = str(ch_meta.get("title") or "")

    v2_chapters: list[dict[str, Any]] = []
    for seq_ch_num, old_ch in enumerate(sorted(ch_to_scenes), start=1):
        v2_chapters.append(
            {
                "number": seq_ch_num,
                "title": v1_chapter_titles.get(old_ch) or f"Chapter {seq_ch_num}",
                "scenes": ch_to_scenes[old_ch],
            }
        )

    # Assemble v2 story-plan.json
    expectations_list = v1.get("genre_expectations") if isinstance(v1.get("genre_expectations"), dict) else {}
    plan_v2: dict[str, Any] = {
        "schema_version": 2,
        "book_id": str(v1.get("book_id") or dst.name),
        "title": str(v1.get("title") or dst.name),
        "brief": brief_v2,
        "genre_expectations": {
            "external": [str(x) for x in (expectations_list.get("external") or [])],
            "internal": [str(x) for x in (expectations_list.get("internal") or [])],
        },
        "antagonist": ant_v2,
        **({"deaths_offpage": v1["deaths_offpage"]} if "deaths_offpage" in v1 else {}),
        **({"clock": clock_v2} if clock_v2 else {}),
        **({"personal_stakes": stakes_v2} if stakes_v2 else {}),
        "acts": v2_acts,
        "genre_milestones": milestones_v2,
        "clues": clues_v2,
        "scenes": v2_scenes,
        "chapters": v2_chapters,
    }
    write_json(dst / "story-plan.json", plan_v2)

    # Copy/rename markdown files
    files_copied = 0
    for old_ch, src_file in wc_v1_files.items():
        sid = ch_to_first.get(old_ch)
        if not sid:
            continue
        sc = v2_scenes_by_id[sid]
        dest_file = dst / "working-copy" / f"{sid}-{sc['slug']}.md"
        shutil.copy2(src_file, dest_file)
        files_copied += 1

    for old_ch, src_file in ms_v1_files.items():
        sid = ch_to_first.get(old_ch)
        if not sid:
            continue
        sc = v2_scenes_by_id[sid]
        dest_file = dst / "manuscript" / f"{sid}-{sc['slug']}.md"
        shutil.copy2(src_file, dest_file)
        files_copied += 1

    # book.json
    if (src / "book.json").is_file():
        bmeta = read_json(src / "book.json")
        bmeta.setdefault("book_id", plan_v2["book_id"])
        bmeta.setdefault("title", plan_v2["title"])
        write_json(dst / "book.json", bmeta)
    else:
        write_json(
            dst / "book.json",
            {
                "book_id": plan_v2["book_id"],
                "number": 1,
                "title": plan_v2["title"],
                "status": "drafted" if wc_v1_files else "planned",
            },
        )

    # canon.json
    if (src / "canon.json").is_file():
        canon_v1 = read_json(src / "canon.json")
        canon_v2 = copy.deepcopy(canon_v1)
        if "required_beats" in canon_v2:
            canon_v2["required_beats"] = _remap_chapter_keyed_map(canon_v2["required_beats"], ch_to_first)
        if "subplot_beats" in canon_v2:
            canon_v2["subplot_beats"] = _remap_chapter_keyed_map(canon_v2["subplot_beats"], ch_to_first)
        if isinstance(canon_v2.get("embargo"), list):
            new_embargo = []
            for emb in canon_v2["embargo"]:
                if not isinstance(emb, dict):
                    continue
                item = copy.deepcopy(emb)
                fc_ch = item.pop("first_chapter", None)
                if fc_ch is None:
                    fc_ch = item.pop("reveal_ch", None)
                if isinstance(fc_ch, int) and fc_ch in ch_to_first and "reveal_scene" not in item:
                    item["reveal_scene"] = ch_to_first[fc_ch]
                if "pattern" in item and "term" not in item:
                    item["term"] = item.pop("pattern")
                if "why" in item and "secret" not in item:
                    item["secret"] = item.pop("why")
                new_embargo.append(item)
            canon_v2["embargo"] = new_embargo
        if isinstance(canon_v2.get("document_contents"), dict):
            for doc_spec in canon_v2["document_contents"].values():
                if isinstance(doc_spec, dict) and isinstance(doc_spec.get("chapters"), list) and "scenes" not in doc_spec:
                    chs = doc_spec.pop("chapters")
                    doc_spec["scenes"] = [
                        ch_to_first[int(c)] for c in chs if isinstance(c, int) and int(c) in ch_to_first
                    ]
        write_json(dst / "canon.json", canon_v2)

    # scrub-config.json & story/
    if (src / "scrub-config.json").is_file():
        shutil.copy2(src / "scrub-config.json", dst / "scrub-config.json")
    if (src / "story").is_dir():
        shutil.copytree(src / "story", dst / "story", dirs_exist_ok=True)

    return {
        "ok": True,
        "source_dir": str(src),
        "out_dir": str(dst),
        "scenes_migrated": len(v2_scenes),
        "chapters_migrated": len(v2_chapters),
        "files_copied": files_copied,
    }
