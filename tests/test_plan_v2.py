"""Tests for Story Plan v2 linting and scene/chapter slicing."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from plotlint.plan import (
    format_chapter_brief,
    format_report,
    format_scene_brief,
    lint_book,
    slice_chapter,
    slice_scene,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"
FIXTURE_BOOK = FIXTURE / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"


def _copy_fixture_book(tmp_path: Path) -> Path:
    dest_ws = tmp_path / "ws"
    shutil.copytree(FIXTURE, dest_ws)
    return dest_ws / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"


def _edit_plan(book: Path, mutate) -> None:
    p = book / "story-plan.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    mutate(data)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def test_lint_book_passes_on_brass_lantern_fixture():
    report = lint_book(FIXTURE_BOOK)
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["warnings"] == []
    assert report["stats"]["scenes_total"] == 6
    assert report["stats"]["scenes_beats_filled"] == 6
    assert report["stats"]["acts_beats_filled"] == 3
    text = format_report(report)
    assert "VALID" in text
    assert "01-the-brass-lantern" in text


def test_lint_detects_missing_act_beats(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        g["acts"][0]["beats"]["climax"] = ""

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-ACT-BEATS" and e["scope"] == "A1" for e in report["errors"])


def test_lint_detects_antagonist_too_late(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        # Mercer first appears in S02 avatars; requiring S01 fails.
        g["antagonist"]["on_page_by_scene"] = "S01"

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-ANTAGONIST" for e in report["errors"])


def test_lint_detects_inverted_clock_window(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        g["clock"]["intro_scene"] = "S06"
        g["clock"]["expires_scene"] = "S01"

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-CLOCK" for e in report["errors"])


def test_lint_detects_unassigned_scene_in_chapters(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        g["chapters"][-1]["scenes"].remove("S06")

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-CHAPTERS" and e["scope"] == "S06" for e in report["errors"])


def test_lint_detects_broken_clue_window(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        g["clues"][0]["intro_scene"] = "S06"
        g["clues"][0]["pays_scene"] = "S02"

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-CLUES" and e["scope"] == "CL-LANTERN" for e in report["errors"])


def test_lint_detects_internal_arc_warning_and_deaths_mismatch(tmp_path: Path):
    book = _copy_fixture_book(tmp_path)

    def mutate(g):
        g["deaths_offpage"] = False
        g["scenes"][-1]["int"] = ["+", "-"]

    _edit_plan(book, mutate)
    report = lint_book(book)
    assert report["ok"] is False
    assert any(e["code"] == "PL-DEATHS" for e in report["errors"])
    assert any(w["code"] == "PL-INTARC" and w["scope"] == "S06" for w in report["warnings"])


def test_slice_scene_and_chapter():
    s1 = slice_scene(FIXTURE_BOOK, "S01")
    assert s1["scene_id"] == "S01"
    assert s1["act"]["id"] == "A1"
    assert s1["premise_line"]
    assert s1["clock"]["active"] is True
    assert s1["antagonist"]["due_by_here"] is True
    assert "H-19" in s1["required_beats"]
    assert any(e["term"] == "forged mortgage" for e in s1["embargo_active"])
    assert any(c["id"] == "CL-LANTERN" for c in s1["clues_plant"])

    brief_txt = format_scene_brief(s1)
    assert "Scene Brief: S01" in brief_txt
    assert "Active Embargo" in brief_txt

    s4 = slice_scene(FIXTURE_BOOK, "S04")
    assert s4["embargo_active"] == []
    assert any(e["term"] == "forged mortgage" for e in s4["embargo_unlocked"])

    ch1 = slice_chapter(FIXTURE_BOOK, 1)
    assert ch1["chapter"]["number"] == 1
    assert [sb["scene_id"] for sb in ch1["scenes"]] == ["S01", "S02"]
    assert set(ch1["threads"]) == {"case", "town", "personal"}
    ch_txt = format_chapter_brief(ch1)
    assert "Chapter 1: The Drop Box" in ch_txt
    assert "S01" in ch_txt and "S02" in ch_txt
