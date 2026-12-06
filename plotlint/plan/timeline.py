"""Scene chronology and story/timeline.md validation for Story Plan v2."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import issue, parse_day_number, scene_by_id, scene_index_map


def parse_timeline_table(timeline_path: Path) -> list[dict[str, str]]:
    """Parse markdown table rows from story/timeline.md."""
    rows: list[dict[str, str]] = []
    for raw_line in timeline_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        first = cells[0]
        if first.lower() in {"scene", "snn", "id"} or set(first) <= {"-", ":"}:
            continue
        if not re.fullmatch(r"S\d+", first):
            continue
        rows.append(
            {
                "scene_id": first,
                "day": cells[1] if len(cells) > 1 else "",
                "time": cells[2] if len(cells) > 2 else "",
                "elapsed": cells[3] if len(cells) > 3 else "",
                "event": cells[4] if len(cells) > 4 else "",
            }
        )
    return rows


def _parse_hhmm(time_str: str) -> int | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", time_str.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh * 60 + mm
    return None


def check_timeline(book_root: str | Path) -> dict[str, Any]:
    """Validate story/timeline.md against story-plan.json scene chronology and clock."""
    context = ctx.load_context(book_root)
    book_dir = context["book_dir"]
    plan = context["plan"]

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    tl_path = book_dir / "story" / "timeline.md"
    if not tl_path.is_file():
        errors.append(issue("TIMELINE-MISSING", "story/timeline.md", "story/timeline.md does not exist"))
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": {"rows": 0}}

    rows = parse_timeline_table(tl_path)
    scenes_map = scene_by_id(plan)
    s_idx = scene_index_map(plan)

    row_by_scene: dict[str, dict[str, str]] = {}
    prev_day: int | None = None
    prev_time: int | None = None
    prev_sid: str = ""

    for row in rows:
        sid = row["scene_id"]
        if sid in row_by_scene:
            errors.append(issue("TIMELINE-DUPLICATE", sid, f"duplicate timeline row for {sid}"))
        row_by_scene[sid] = row

        if sid not in scenes_map:
            warnings.append(issue("TIMELINE-EXTRA", sid, f"timeline row '{sid}' does not exist in story-plan.json"))

        day_num = parse_day_number(row["day"])
        if day_num is None:
            errors.append(issue("TIMELINE-DAY", sid, f"unparseable day value '{row['day']}' in timeline.md"))
            continue

        if prev_day is not None and day_num < prev_day:
            errors.append(
                issue(
                    "TIMELINE-ORDER",
                    sid,
                    f"{sid} day {day_num} goes backward after {prev_sid} day {prev_day}",
                )
            )
        cur_time = _parse_hhmm(row["time"])
        if prev_day is not None and day_num == prev_day and prev_time is not None and cur_time is not None:
            if cur_time < prev_time:
                warnings.append(
                    issue(
                        "TIMELINE-TIME",
                        sid,
                        f"{sid} time {row['time']} precedes {prev_sid} time on Day {day_num}",
                    )
                )
        prev_day = day_num
        prev_time = cur_time
        prev_sid = sid

    # Verify every scene in story-plan.json has a matching timeline row and matching day
    prev_plan_day: int | None = None
    prev_plan_sid: str = ""
    for sc in plan.get("scenes") or []:
        if not isinstance(sc, dict) or not sc.get("id"):
            continue
        sid = str(sc["id"])
        plan_day_raw = str(sc.get("day") or "").strip()
        plan_day_num = parse_day_number(plan_day_raw)

        if plan_day_num is not None:
            if prev_plan_day is not None and plan_day_num < prev_plan_day:
                errors.append(
                    issue(
                        "TIMELINE-ORDER",
                        sid,
                        f"story-plan scene {sid} day {plan_day_num} precedes {prev_plan_sid} day {prev_plan_day}",
                    )
                )
            prev_plan_day = plan_day_num
            prev_plan_sid = sid

        if sid not in row_by_scene:
            errors.append(issue("TIMELINE-COVERAGE", sid, f"scene '{sid}' is missing from story/timeline.md"))
            continue

        tl_day_raw = row_by_scene[sid]["day"].strip()
        tl_day_num = parse_day_number(tl_day_raw)
        if plan_day_num is not None and tl_day_num is not None:
            if plan_day_num != tl_day_num:
                errors.append(
                    issue(
                        "TIMELINE-MISMATCH",
                        sid,
                        f"timeline.md day '{tl_day_raw}' does not match story-plan.json day '{plan_day_raw}'",
                    )
                )
        elif plan_day_raw.lower() != tl_day_raw.lower():
            errors.append(
                issue(
                    "TIMELINE-MISMATCH",
                    sid,
                    f"timeline.md day '{tl_day_raw}' does not match story-plan.json day '{plan_day_raw}'",
                )
            )

    # Clock window check
    clk = plan.get("clock") or {}
    if isinstance(clk, dict) and clk:
        intro = str(clk.get("intro_scene") or "").strip()
        expires = str(clk.get("expires_scene") or "").strip()
        if intro and expires:
            if intro not in s_idx or expires not in s_idx:
                errors.append(
                    issue(
                        "TIMELINE-CLOCK",
                        "clock",
                        f"clock references unknown scene(s): intro={intro!r}, expires={expires!r}",
                    )
                )
            elif s_idx[intro] >= s_idx[expires]:
                errors.append(
                    issue(
                        "TIMELINE-CLOCK",
                        "clock",
                        f"clock intro_scene '{intro}' must precede expires_scene '{expires}'",
                    )
                )
            elif intro in row_by_scene and expires in row_by_scene:
                d_intro = parse_day_number(row_by_scene[intro]["day"])
                d_exp = parse_day_number(row_by_scene[expires]["day"])
                if d_intro is not None and d_exp is not None and d_intro > d_exp:
                    errors.append(
                        issue(
                            "TIMELINE-CLOCK",
                            "clock",
                            f"clock intro_scene {intro} (Day {d_intro}) occurs after expires_scene {expires} (Day {d_exp})",
                        )
                    )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "book_id": plan.get("book_id") or book_dir.name,
            "rows": len(rows),
            "scenes_total": len(scenes_map),
        },
    }


def format_timeline(report: dict[str, Any]) -> str:
    """Format a check_timeline report into a readable summary."""
    stats = report.get("stats") or {}
    errors = report.get("errors") or []
    warnings = report.get("warnings") or []
    status = "VALID" if report.get("ok") else f"INVALID ({len(errors)} error(s))"

    lines = [
        f"=== Timeline Check: {stats.get('book_id', '?')} [{status}] ===",
        f"  timeline rows: {stats.get('rows', 0)} | plan scenes: {stats.get('scenes_total', 0)}",
    ]
    for err in errors:
        lines.append(f"  ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in warnings:
        lines.append(f"  WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    return "\n".join(lines)
