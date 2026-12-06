"""Shared internal helpers for the plotlint.plan package."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import context as ctx

VALID_SHIFTS = {"+", "-", "++", "--"}
VALID_TURN = {"action", "revelation"}
VALID_DILEMMA = {"hard-choice", "competing-goods"}
BEAT_KEYS = (
    "inciting",
    "complication",
    "turn",
    "dilemma",
    "climax",
    "resolution",
)


def issue(code: str, scope: str, message: str) -> dict[str, str]:
    """Build a normalized issue record."""
    return {"code": code, "scope": scope, "message": message}


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object file with BookContextError on parse failure."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ctx.BookContextError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ctx.BookContextError(f"Expected JSON object in {path}")
    return data


def write_json(path: Path, data: dict[str, Any]) -> Path:
    """Write formatted JSON object atomically-enough for CLI/tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def scene_index_map(plan: dict[str, Any]) -> dict[str, int]:
    """Return {scene_id: 0-based index} for scenes in plan order."""
    return {
        str(sc["id"]): idx
        for idx, sc in enumerate(plan.get("scenes", []))
        if isinstance(sc, dict) and sc.get("id")
    }


def scene_by_id(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {scene_id: scene_dict} preserving plan order."""
    return {
        str(sc["id"]): sc
        for sc in plan.get("scenes", [])
        if isinstance(sc, dict) and sc.get("id")
    }


def milestone_scene_ids(milestone: dict[str, Any]) -> list[str]:
    """Normalize scene_id / scene_ids on a genre milestone."""
    ids = milestone.get("scene_ids")
    if isinstance(ids, list) and ids:
        return [str(s) for s in ids if s]
    sid = milestone.get("scene_id")
    return [str(sid)] if sid else []


def scene_thread_keys(scene: dict[str, Any], canon: dict[str, Any] | None = None) -> list[str]:
    """Return thread keys active on a scene from scene.threads or canon.subplot_beats."""
    keys: list[str] = []
    for item in scene.get("threads") or []:
        if isinstance(item, dict):
            if item.get("rest"):
                continue
            k = item.get("key") or item.get("thread")
            if k:
                keys.append(str(k))
        elif isinstance(item, str) and item:
            keys.append(item)
    if not keys and canon:
        sid = str(scene.get("id", ""))
        beats = (canon.get("subplot_beats") or {}).get(sid) or []
        for item in beats:
            if isinstance(item, dict):
                if item.get("rest") or "density_waiver" in item:
                    continue
                k = item.get("key") or item.get("thread")
                if k:
                    keys.append(str(k))
            elif isinstance(item, str) and item:
                keys.append(item)
    return keys


def scene_markdown_map(book_root: Path, folder: str = "working-copy") -> dict[str, Path]:
    """Map SNN scene IDs to their markdown files in book_root / folder."""
    target = book_root / folder
    if not target.is_dir():
        return {}
    mapping: dict[str, Path] = {}
    for p in sorted(target.glob("S[0-9][0-9]*-*.md")):
        sid = p.name.split("-", 1)[0]
        mapping[sid] = p
    for p in sorted(target.glob("S[0-9][0-9]*.md")):
        sid = p.stem
        if re.fullmatch(r"S\d+", sid) and sid not in mapping:
            mapping[sid] = p
    return mapping


def parse_day_number(day_value: Any) -> int | None:
    """Extract integer day number from 'Day N' or integer strings."""
    if isinstance(day_value, int) and not isinstance(day_value, bool):
        return day_value
    if not isinstance(day_value, str):
        return None
    text = day_value.strip()
    m = re.search(r"\bDay\s+(-?\d+)\b", text, re.IGNORECASE)
    if m:
        return int(m.group(1))
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return None


def validate_beats(
    brief_obj: Any,
    scope: str,
    code: str,
    errors: list[dict[str, str]],
) -> bool:
    """Validate a beats dict; append errors and return True iff complete & valid."""
    if not isinstance(brief_obj, dict):
        errors.append(issue(code, scope, "beats must be an object or null"))
        return False

    valid = True
    for field in ("inciting", "complication", "climax", "resolution"):
        val = brief_obj.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(issue(code, scope, f"beats.{field} is missing or empty"))
            valid = False

    turn_obj = brief_obj.get("turn")
    if not isinstance(turn_obj, dict):
        errors.append(issue(code, scope, "beats.turn is missing"))
        valid = False
    else:
        turn_type = turn_obj.get("type")
        turn_what = turn_obj.get("what")
        if turn_type not in VALID_TURN:
            errors.append(
                issue(
                    code,
                    scope,
                    f"beats.turn.type '{turn_type}' must be one of {sorted(VALID_TURN)}",
                )
            )
            valid = False
        if not isinstance(turn_what, str) or not turn_what.strip():
            errors.append(issue(code, scope, "beats.turn.what is missing or empty"))
            valid = False

    dilemma_obj = brief_obj.get("dilemma")
    if not isinstance(dilemma_obj, dict):
        errors.append(issue(code, scope, "beats.dilemma is missing"))
        valid = False
    else:
        dilemma_type = dilemma_obj.get("type")
        dilemma_q = dilemma_obj.get("q")
        if dilemma_type not in VALID_DILEMMA:
            errors.append(
                issue(
                    code,
                    scope,
                    f"beats.dilemma.type '{dilemma_type}' must be one of {sorted(VALID_DILEMMA)}",
                )
            )
            valid = False
        if not isinstance(dilemma_q, str) or not dilemma_q.strip():
            errors.append(issue(code, scope, "beats.dilemma.q is missing or empty"))
            valid = False

    return valid
