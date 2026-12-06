"""Tests for v1-to-v2 Story Plan migrator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema

from plotlint.plan import lint_book, migrate_v1_to_v2

V2_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "story-plan.v2.schema.json"


def _snapshot_dir(root: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(root))
            snap[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snap


def _make_synthetic_v1_book(root: Path) -> Path:
    book = root / "v1-book"
    (book / "working-copy").mkdir(parents=True)
    (book / "manuscript").mkdir(parents=True)
    (book / "story").mkdir(parents=True)

    v1_plan = {
        "book_id": "01-harbor-ledger",
        "title": "The Harbor Ledger",
        "brief": {
            "genre": {
                "primary_genre": "Mystery > Cozy Whodunit",
                "internal_arc": "Character Arc > Trust Restored",
                "timespan": "Single week",
                "setting_realism": "Grounded contemporary",
                "prose_style": "Crisp",
                "narrative_structure": "Three-act",
            },
            "pov": "First person, Clara Reed",
            "protagonist_goals": {
                "external_goal": "Recover the missing harbor ledger before dusk.",
                "internal_need": "Trust her neighbor instead of working alone.",
            },
            "core_stakes": {
                "external": ["Justice", "Injustice"],
                "internal": ["Trust", "Suspicion"],
            },
            "premise_line": "Truth surfaces when neighbors share the burden.",
            "three_act": {
                "act_1": [1, 1],
                "act_2": [2, 2],
                "act_3": [3, 3],
            },
        },
        "genre_expectations": {
            "external": ["focal_artifact", "clock"],
            "internal": ["point_of_no_return"],
        },
        "antagonist": {
            "name": "Victor Hale",
            "token": "Hale",
            "on_page_by": 2,
            "role": "culprit",
        },
        "clock": {
            "type": "Evening ferry departure",
            "intro_ch": 1,
            "expires_ch": 3,
            "anchor": "Ferry sails at six",
        },
        "genre_milestones": [
            {"id": "focal_artifact", "axis": "external", "ch": 1, "anchor": "ledger key"},
            {"id": "clock", "axis": "external", "chs": [1, 3], "anchor": "six o'clock ferry"},
            {"id": "point_of_no_return", "axis": "internal", "ch": 2, "anchor": "signed statement"},
        ],
        "clues": [
            {
                "id": "CL-KEY",
                "kind": "technical",
                "intro_ch": 1,
                "pays_ch": 3,
                "anchor": "Brass desk key #4",
            }
        ],
        "scenes": [
            {
                "ch": 1,
                "scene": "Opening Discovery",
                "location": "Wharf Office",
                "day": 1,
                "avatars": ["Clara Reed"],
                "event": "Clara finds the numbered brass key inside the coat pocket.",
                "ext": ["+", "-"],
                "int": ["+", "-"],
                "clues_in": ["CL-KEY"],
                "clues_out": [],
                "beats": {
                    "inciting": "Clara unlocks the office door and sees the overturned drawer.",
                    "complication": "The logbook is gone.",
                    "turn": {"type": "action", "what": "She picks up brass key #4."},
                    "dilemma": {"type": "hard-choice", "q": "Call the constable or check the dock first?"},
                    "climax": "She pockets the key and heads down the pier.",
                    "resolution": "The evening ferry deadline begins.",
                },
            },
            {
                "ch": 2,
                "scene": "Ferry Confrontation",
                "location": "Ferry Slip",
                "day": 1,
                "avatars": ["Clara Reed", "Victor Hale"],
                "event": "Victor Hale denies boarding the mail launch.",
                "ext": ["-", "--"],
                "int": ["-", "--"],
                "clues_in": [],
                "clues_out": [],
                "beats": None,
            },
            {
                "ch": 3,
                "scene": "Public Close",
                "location": "Harbor Hall",
                "day": 2,
                "avatars": ["Clara Reed", "Victor Hale"],
                "event": "Clara matches brass key #4 to Victor Hale's locker.",
                "ext": ["--", "+"],
                "int": ["--", "+"],
                "clues_in": [],
                "clues_out": ["CL-KEY"],
                "beats": None,
            },
        ],
    }
    (book / "story-plan.json").write_text(json.dumps(v1_plan, indent=2) + "\n", encoding="utf-8")
    (book / "canon.json").write_text(
        json.dumps(
            {
                "required_beats": {"1": ["brass key"], "3": ["locker"]},
                "embargo": [{"pattern": "forged manifest", "why": "reveal ch3", "first_chapter": 3}],
                "continuity": {"contradiction_patterns": []},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (book / "scrub-config.json").write_text(json.dumps({"style_packs": ["universal"]}, indent=2), encoding="utf-8")
    (book / "story" / "timeline.md").write_text("# Timeline\n", encoding="utf-8")

    (book / "working-copy" / "01-opening.md").write_text("Clara found the brass key at dawn.\n", encoding="utf-8")
    (book / "working-copy" / "02-confrontation.md").write_text("Victor Hale stood by the ferry rail.\n", encoding="utf-8")
    (book / "working-copy" / "03-close.md").write_text("The key opened Hale's locker before six.\n", encoding="utf-8")
    return book


def test_migrate_v1_to_v2_schema_valid_and_lint_clean(tmp_path: Path):
    src = _make_synthetic_v1_book(tmp_path)
    before = _snapshot_dir(src)

    out = tmp_path / "v2-book"
    summary = migrate_v1_to_v2(src, out)
    assert summary["ok"] is True
    assert summary["scenes_migrated"] == 3
    assert summary["chapters_migrated"] == 3

    # Source must be completely untouched
    assert _snapshot_dir(src) == before

    # Validate migrated story-plan.json against v2 JSON schema
    v2_plan = json.loads((out / "story-plan.json").read_text(encoding="utf-8"))
    v2_schema = json.loads(V2_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=v2_plan, schema=v2_schema)

    assert v2_plan["schema_version"] == 2
    assert v2_plan["antagonist"]["on_page_by_scene"] == "S02"
    assert v2_plan["clock"]["intro_scene"] == "S01"
    assert v2_plan["clock"]["expires_scene"] == "S03"
    assert v2_plan["clues"][0]["intro_scene"] == "S01"
    assert v2_plan["clues"][0]["pays_scene"] == "S03"
    assert "CL-KEY" in v2_plan["scenes"][0]["clues_out"]
    assert "CL-KEY" in v2_plan["scenes"][2]["clues_in"]

    # Renamed markdown files and converted canon.json keys
    assert (out / "working-copy" / "S01-opening.md").is_file()
    assert (out / "working-copy" / "S02-confrontation.md").is_file()
    assert (out / "working-copy" / "S03-close.md").is_file()
    assert (out / "book.json").is_file()
    assert (out / "scrub-config.json").is_file()

    canon = json.loads((out / "canon.json").read_text(encoding="utf-8"))
    assert "S01" in canon["required_beats"]
    assert "S03" in canon["required_beats"]
    assert canon["embargo"][0]["reveal_scene"] == "S03"

    # lint_book runs cleanly on the migrated v2 book
    report = lint_book(out)
    assert report["ok"] is True
    assert report["errors"] == []


def test_migrate_v1_normalizes_dict_soft_secondary_clock(tmp_path: Path):
    src = _make_synthetic_v1_book(tmp_path)
    plan_path = src / "story-plan.json"
    v1_plan = json.loads(plan_path.read_text(encoding="utf-8"))
    v1_plan["clock"]["soft_secondary"] = {"type": "harbor_auction", "intro_ch": 2}
    plan_path.write_text(json.dumps(v1_plan, indent=2) + "\n", encoding="utf-8")

    out = tmp_path / "v2-soft-secondary"
    migrate_v1_to_v2(src, out)

    v2_plan = json.loads((out / "story-plan.json").read_text(encoding="utf-8"))
    v2_schema = json.loads(V2_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=v2_plan, schema=v2_schema)
    assert v2_plan["clock"]["soft_secondary"] is True
    assert "harbor_auction" in v2_plan["clock"]["anchor"]
