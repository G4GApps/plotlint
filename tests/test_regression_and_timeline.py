"""Tests for regression, timeline, series lint, object sweep, promise scan, and lock gate."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from plotlint.plan import (
    check_timeline,
    format_regression,
    format_series_report,
    format_timeline,
    lint_series,
    lock_scene,
    object_sweep,
    promise_scan,
    run_regression,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"
FIXTURE_SERIES = FIXTURE / "series" / "alder-bay-mysteries"
FIXTURE_BOOK = FIXTURE_SERIES / "books" / "01-the-brass-lantern"


def _copy_fixture_ws(tmp_path: Path) -> tuple[Path, Path]:
    dest_ws = tmp_path / "ws"
    shutil.copytree(FIXTURE, dest_ws)
    series_dir = dest_ws / "series" / "alder-bay-mysteries"
    book_dir = series_dir / "books" / "01-the-brass-lantern"
    return series_dir, book_dir


def test_regression_and_timeline_pass_on_brass_lantern():
    reg = run_regression(FIXTURE_BOOK)
    assert reg["ok"] is True
    assert reg["errors"] == []
    assert reg["warnings"] == []
    assert reg["stats"]["scenes_checked"] == 6
    assert "PASS" in format_regression(reg)

    tl = check_timeline(FIXTURE_BOOK)
    assert tl["ok"] is True
    assert tl["errors"] == []
    assert tl["warnings"] == []
    assert tl["stats"]["rows"] == 6
    assert "VALID" in format_timeline(tl)


def test_regression_detects_embargo_leak(tmp_path: Path):
    _, book = _copy_fixture_ws(tmp_path)
    s01 = book / "working-copy" / "S01-morning-alarm.md"
    s01.write_text(s01.read_text(encoding="utf-8") + "\nSomeone whispered about the forged mortgage.\n", encoding="utf-8")

    reg = run_regression(book)
    assert reg["ok"] is False
    assert any(e["code"] == "EMBARGO" and e["scope"] == "S01" for e in reg["errors"])


def test_regression_detects_missing_required_beat(tmp_path: Path):
    _, book = _copy_fixture_ws(tmp_path)
    s01 = book / "working-copy" / "S01-morning-alarm.md"
    s01.write_text(s01.read_text(encoding="utf-8").replace("H-19", "broken-plate"), encoding="utf-8")

    reg = run_regression(book)
    assert reg["ok"] is False
    assert any(e["code"] == "REQUIRED" and e["scope"] == "S01" for e in reg["errors"])


def test_regression_detects_know_gate_docs_and_optional_registry(tmp_path: Path):
    _, book = _copy_fixture_ws(tmp_path)
    s02 = book / "working-copy" / "S02-harbor-manifest.md"
    s02.write_text(
        s02.read_text(encoding="utf-8").replace("low water 20:42", "high slack")
        + "\nNora realized Mercer forged the mortgage and filed Ticket 999.\n",
        encoding="utf-8",
    )
    canon_path = book / "canon.json"
    canon = json.loads(canon_path.read_text(encoding="utf-8"))
    canon["continuity"]["ticket_registry"] = {"101": "lantern tag"}
    canon_path.write_text(json.dumps(canon, indent=2) + "\n", encoding="utf-8")

    reg = run_regression(book, scene_id="S02")
    assert reg["ok"] is False
    codes = {e["code"] for e in reg["errors"]}
    assert "KNOW-GATE" in codes
    assert "DOCS" in codes
    assert "REGISTRY" in codes


def test_timeline_detects_out_of_order_day(tmp_path: Path):
    _, book = _copy_fixture_ws(tmp_path)
    tl_path = book / "story" / "timeline.md"
    tl_text = tl_path.read_text(encoding="utf-8").replace("| S04 | Day 2 |", "| S04 | Day 1 |")
    tl_path.write_text(tl_text, encoding="utf-8")

    tl = check_timeline(book)
    assert tl["ok"] is False
    codes = {e["code"] for e in tl["errors"]}
    assert "TIMELINE-ORDER" in codes
    assert "TIMELINE-MISMATCH" in codes


def test_series_lint_passes_and_catches_unresolved_payoff(tmp_path: Path):
    ok_report = lint_series(FIXTURE_SERIES)
    assert ok_report["ok"] is True
    assert ok_report["errors"] == []
    assert "VALID" in format_series_report(ok_report)

    series_dir, _ = _copy_fixture_ws(tmp_path)
    sp_path = series_dir / "series-plan.json"
    plan = json.loads(sp_path.read_text(encoding="utf-8"))
    plan["series_threads"][0]["payoff_book"] = ""
    sp_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    bad_report = lint_series(series_dir)
    assert bad_report["ok"] is False
    assert any(e["code"] == "SERIES-THREADS" for e in bad_report["errors"])


def test_object_sweep_and_promise_scan(tmp_path: Path):
    obj_ok = object_sweep(FIXTURE_BOOK)
    assert obj_ok["ok"] is True
    assert obj_ok["errors"] == []

    prom_ok = promise_scan(FIXTURE_BOOK)
    assert prom_ok["ok"] is True
    assert prom_ok["errors"] == []

    _, book = _copy_fixture_ws(tmp_path)
    plan_path = book / "story-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["clues"][0]["intro_scene"] = "S06"
    plan["clues"][0]["pays_scene"] = "S02"
    # Remove "town" from S06 so "town" ends in S04 (A2) instead of A3
    plan["scenes"][-1]["threads"] = [t for t in plan["scenes"][-1]["threads"] if t["key"] != "town"]
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    obj_bad = object_sweep(book)
    assert obj_bad["ok"] is False
    assert any(e["code"] == "OBJ-CLUE" for e in obj_bad["errors"])

    prom_bad = promise_scan(book)
    assert prom_bad["ok"] is False
    assert any(e["code"] == "PROMISE-THREAD" and e["scope"] == "town" for e in prom_bad["errors"])


def test_lock_scene_blocks_failures_and_locks_when_clean(tmp_path: Path):
    _, book = _copy_fixture_ws(tmp_path)

    # Inject a scrub failure first — should NOT lock
    blocked = lock_scene(
        book,
        "S01",
        scrub_checker=lambda path: {"ok": False, "errors": [{"message": "banned filler"}]},
    )
    assert blocked["ok"] is False
    assert blocked["locked"] is False
    assert not (book / "manuscript" / "S01-morning-alarm.md").exists()

    # Now pass cleanly
    locked = lock_scene(book, "S01", scrub_checker=lambda path: {"ok": True})
    assert locked["ok"] is True
    assert locked["locked"] is True
    man_file = book / "manuscript" / "S01-morning-alarm.md"
    assert man_file.is_file()
    plan = json.loads((book / "story-plan.json").read_text(encoding="utf-8"))
    assert plan["scenes"][0]["status"] == "locked"
