"""CLI integration tests for plotlint.cli."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from plotlint.cli import main

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_WS = ROOT / "tests" / "fixtures" / "brass-lantern"
FIXTURE_SERIES = FIXTURE_WS / "series" / "alder-bay-mysteries"
FIXTURE_BOOK = FIXTURE_SERIES / "books" / "01-the-brass-lantern"
_VENV_BIN = ROOT / ".venv" / "bin" / "plotlint"
_SYS_BIN = Path(sys.executable).parent / "plotlint"
PLOTLINT_BIN = (
    _VENV_BIN
    if _VENV_BIN.exists()
    else (_SYS_BIN if _SYS_BIN.exists() else Path(shutil.which("plotlint") or "plotlint"))
)


def _copy_fixture_book(tmp_path: Path) -> Path:
    dest_ws = tmp_path / "ws"
    shutil.copytree(FIXTURE_WS, dest_ws)
    return dest_ws / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"


def _make_v1_book(root: Path) -> Path:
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
                "beats": {
                    "inciting": "Victor Hale blocks the gangway.",
                    "complication": "Deckhands corroborate his alibi.",
                    "turn": {"type": "revelation", "what": "Clara spots fresh ink on Hale's cuff."},
                    "dilemma": {"type": "competing-goods", "q": "Confront Hale alone or wait for backup?"},
                    "climax": "She signs the formal complaint with the harbor master.",
                    "resolution": "Hale retreats toward the warehouse.",
                },
            },
            {
                "ch": 3,
                "scene": "Boathouse Ledger",
                "location": "East Boathouse",
                "day": 2,
                "avatars": ["Clara Reed", "Victor Hale"],
                "event": "Brass key #4 opens the locker holding the harbor ledger.",
                "ext": ["--", "++"],
                "int": ["-", "+"],
                "clues_in": [],
                "clues_out": ["CL-KEY"],
                "beats": {
                    "inciting": "Clara tests brass key #4 on the boathouse locker.",
                    "complication": "Hale arrives before the bell rings six.",
                    "turn": {"type": "action", "what": "Neighbors bar the pier gate."},
                    "dilemma": {"type": "hard-choice", "q": "Hand the ledger to the constable or read it aloud?"},
                    "climax": "Clara unlocks the case and presents the ledger.",
                    "resolution": "Order returns to the harbor before dusk.",
                },
            },
        ],
    }
    (book / "story-plan.json").write_text(json.dumps(v1_plan, indent=2), encoding="utf-8")
    (book / "working-copy" / "01-opening-discovery.md").write_text(
        "Clara unlocked the wharf office door and pocketed brass key #4.\n",
        encoding="utf-8",
    )
    (book / "working-copy" / "02-ferry-confrontation.md").write_text(
        "Victor Hale stood beside the ferry slip.\n",
        encoding="utf-8",
    )
    (book / "working-copy" / "03-boathouse-ledger.md").write_text(
        "The key turned in the boathouse locker before six.\n",
        encoding="utf-8",
    )
    return book


def test_subprocess_entrypoint_help_and_status():
    res_help = subprocess.run(
        [str(PLOTLINT_BIN), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_help.returncode == 0
    assert "plotlint" in res_help.stdout
    assert "export-bundle" in res_help.stdout

    res_status = subprocess.run(
        [str(PLOTLINT_BIN), "status", str(FIXTURE_BOOK), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_status.returncode == 0
    payload = json.loads(res_status.stdout)
    assert payload["book_id"] == "01-the-brass-lantern"
    assert payload["total_scenes"] == 6


def test_init_new_book_and_new_scene(tmp_path: Path, capsys):
    ws = tmp_path / "studio"
    rc = main(
        [
            "init",
            str(ws),
            "--author",
            "Elena Marsh",
            "--series",
            "Cedar Point Cases",
            "--genre",
            "cozy-mystery",
        ]
    )
    assert rc == 0
    assert (ws / "plotlint.json").is_file()
    assert (ws / "authors" / "elena-marsh" / "author.json").is_file()
    assert (ws / "series" / "cedar-point-cases" / "series.json").is_file()
    capsys.readouterr()

    rc_book = main(
        [
            "new",
            "book",
            "The Locker Key",
            "--series",
            "cedar-point-cases",
            "--number",
            "1",
            "--workspace",
            str(ws),
            "--json",
        ]
    )
    assert rc_book == 0
    book_out = json.loads(capsys.readouterr().out)
    assert book_out["book_id"] == "01-the-locker-key"
    book_dir = Path(book_out["book_dir"])
    assert (book_dir / "story-plan.json").is_file()

    rc_scene = main(
        [
            "new",
            "scene",
            "Morning Locker Check",
            "--book",
            str(book_dir),
            "--act",
            "A1",
            "--chapter",
            "1",
            "--pov",
            "Maya",
            "--json",
        ]
    )
    assert rc_scene == 0
    scene_payload = json.loads(capsys.readouterr().out)
    assert scene_payload["scene"]["id"] == "S01"
    assert (book_dir / "working-copy" / "S01-morning-locker-check.md").is_file()

    rc_status = main(["status", str(book_dir), "--json"])
    assert rc_status == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["total_scenes"] == 1
    assert status_payload["drafted"] == 1


def test_brass_lantern_status_check_plan_and_scrub(capsys):
    assert main(["status", str(FIXTURE_BOOK), "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["total_scenes"] == 6
    assert st["drafted"] == 6

    assert main(["check", str(FIXTURE_BOOK), "--json"]) == 0
    chk = json.loads(capsys.readouterr().out)
    assert chk["ok"] is True
    assert chk["lint"]["ok"] is True
    assert chk["regression"]["ok"] is True
    assert chk["timeline"]["ok"] is True
    assert chk["scrub"]["ok"] is True

    assert main(["plan", "lint", str(FIXTURE_BOOK), "--json"]) == 0
    lint_res = json.loads(capsys.readouterr().out)
    assert lint_res["ok"] is True

    assert main(["plan", "slice", str(FIXTURE_BOOK), "--scene", "S01", "--json"]) == 0
    slice_res = json.loads(capsys.readouterr().out)
    assert slice_res["scene_id"] == "S01"

    assert main(["plan", "slice", str(FIXTURE_BOOK), "--chapter", "1", "--json"]) == 0
    ch_res = json.loads(capsys.readouterr().out)
    assert ch_res["chapter"]["number"] == 1

    assert main(["plan", "regression", str(FIXTURE_BOOK), "--scene", "S01", "--json"]) == 0
    reg_res = json.loads(capsys.readouterr().out)
    assert reg_res["ok"] is True

    assert main(["plan", "timeline", str(FIXTURE_BOOK), "--json"]) == 0
    tl_res = json.loads(capsys.readouterr().out)
    assert tl_res["ok"] is True

    assert main(["plan", "series", str(FIXTURE_SERIES), "--json"]) == 0
    ser_res = json.loads(capsys.readouterr().out)
    assert ser_res["ok"] is True

    assert main(["plan", "sweep", str(FIXTURE_BOOK), "--json"]) == 0
    sw_res = json.loads(capsys.readouterr().out)
    assert sw_res["ok"] is True

    assert main(["scrub", str(FIXTURE_BOOK), "--tense", "past", "--json"]) == 0
    scr_res = json.loads(capsys.readouterr().out)
    assert scr_res["ok"] is True

    s01 = FIXTURE_BOOK / "working-copy" / "S01-morning-alarm.md"
    assert main(["craft", "scrub", str(s01), "--book", str(FIXTURE_BOOK), "--json"]) == 0
    scr_file = json.loads(capsys.readouterr().out)
    assert scr_file["ok"] is True

    s02 = FIXTURE_BOOK / "working-copy" / "S02-harbor-manifest.md"
    assert main(["bleed", str(s01), str(s02), "--json"]) == 0
    bleed_clean = json.loads(capsys.readouterr().out)
    assert bleed_clean["ok"] is True

    assert main(["bleed", str(FIXTURE_BOOK), "--json"]) == 1
    bleed_res = json.loads(capsys.readouterr().out)
    assert bleed_res["ok"] is False
    assert bleed_res["echoes"]

    assert main(["heat", str(FIXTURE_BOOK), "--json"]) == 0
    heat_res = json.loads(capsys.readouterr().out)
    assert heat_res["total_words"] > 900

    assert main(["ceilings", str(FIXTURE_BOOK), "--json"]) == 0
    ceil_res = json.loads(capsys.readouterr().out)
    assert "ceiling_pressure" in ceil_res


def test_build_epub_txt_and_export_bundle(tmp_path: Path, capsys):
    epub_out = tmp_path / "brass-lantern.epub"
    assert main(["build", "epub", str(FIXTURE_BOOK), "--out", str(epub_out), "--json"]) == 0
    epub_res = json.loads(capsys.readouterr().out)
    assert epub_res["ok"] is True
    assert epub_out.is_file()

    txt_out = tmp_path / "brass-lantern.txt"
    assert main(["build", "txt", str(FIXTURE_BOOK), "--out", str(txt_out), "--json"]) == 0
    txt_res = json.loads(capsys.readouterr().out)
    assert txt_res["ok"] is True
    assert txt_out.is_file()

    assert main(["build", "txt", str(FIXTURE_BOOK), "--out", str(txt_out), "--verify", "--json"]) == 0
    verify_res = json.loads(capsys.readouterr().out)
    assert verify_res["ok"] is True
    assert verify_res["matches_existing"] is True

    bundle_out = tmp_path / "bundle-out"
    assert main(["export-bundle", str(FIXTURE_WS), "--out", str(bundle_out), "--json"]) == 0
    bundle_res = json.loads(capsys.readouterr().out)
    assert bundle_res["ok"] is True
    assert (bundle_out / "bundle.json").is_file()
    assert bundle_res["books"] == 1

    docx_out = tmp_path / "brass-lantern.docx"
    assert main(["build", "docx", str(FIXTURE_BOOK), "--out", str(docx_out), "--json"]) == 0
    docx_res = json.loads(capsys.readouterr().out)
    assert docx_res["ok"] is True
    assert docx_out.is_file()
    assert docx_res["chapters"] == 3

    docx_plain = tmp_path / "brass-lantern-plain.docx"
    assert main(["build", "docx", str(FIXTURE_BOOK), "--out", str(docx_plain), "--no-smart-quotes", "--json"]) == 0
    docx_plain_res = json.loads(capsys.readouterr().out)
    assert docx_plain_res["ok"] is True
    assert docx_plain.is_file()

    site_dir = tmp_path / "press-site"
    site_dir.mkdir()
    mock_bin = tmp_path / "mock-press.py"
    mock_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "print('ok', sys.argv[1])\n",
        encoding="utf-8",
    )
    mock_bin.chmod(0o755)
    assert (
        main(
            [
                "press-sync",
                str(FIXTURE_WS),
                "--site-dir",
                str(site_dir),
                "--press-bin",
                str(mock_bin),
                "--json",
            ]
        )
        == 0
    )
    sync_res = json.loads(capsys.readouterr().out)
    assert sync_res["ok"] is True
    assert sync_res["books"] == 1


def test_names_draw_and_check(capsys):
    assert main(["names", "draw", "--count", "3", "--book", str(FIXTURE_BOOK), "--seed", "42", "--json"]) == 0
    drawn = json.loads(capsys.readouterr().out)
    assert drawn["count"] == 3
    assert len(drawn["names"]) == 3

    rc_collide = main(["names", "check", "Julian Mercer", "--book", str(FIXTURE_BOOK), "--json"])
    assert rc_collide == 1
    col = json.loads(capsys.readouterr().out)
    assert col["ok"] is False
    assert col["collisions"]

    rc_clear = main(["names", "check", "Zelda Kestrel", "--book", str(FIXTURE_BOOK), "--json"])
    assert rc_clear == 0
    ok_res = json.loads(capsys.readouterr().out)
    assert ok_res["ok"] is True


def test_lock_and_migrate_v1(tmp_path: Path, capsys):
    book_copy = _copy_fixture_book(tmp_path)
    assert main(["lock", "S01", str(book_copy), "--json"]) == 0
    lock_res = json.loads(capsys.readouterr().out)
    assert lock_res["ok"] is True
    assert lock_res["locked"] is True
    assert (book_copy / "manuscript" / "S01-morning-alarm.md").is_file()

    v1_dir = _make_v1_book(tmp_path)
    v2_out = tmp_path / "v2-out"
    assert main(["migrate-v1", str(v1_dir), "--out", str(v2_out), "--json"]) == 0
    mig_res = json.loads(capsys.readouterr().out)
    assert mig_res["ok"] is True
    assert mig_res["scenes_migrated"] == 3
    assert (v2_out / "story-plan.json").is_file()


def test_marketing_and_audio_commands(tmp_path: Path, capsys):
    promo = tmp_path / "promo.md"
    promo.write_text(
        "---\n"
        "title: Launch Post\n"
        "publish_at: 2026-06-01T14:00:00Z\n"
        "---\n"
        "A quiet harbor mystery unfolds in Alder Bay.\n",
        encoding="utf-8",
    )
    assert main(["marketing", "spoiler", str(promo), "--book", str(FIXTURE_BOOK), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    assert main(["marketing", "slate", str(promo), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    leaky = tmp_path / "leaky.md"
    leaky.write_text("Julian Mercer hid the ledger.\n", encoding="utf-8")
    assert main(["marketing", "spoiler", str(leaky), "--book", str(FIXTURE_BOOK), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False

    assert main(["audio", "env", "--json"]) == 0
    env_res = json.loads(capsys.readouterr().out)
    assert "device" in env_res

    s01 = FIXTURE_BOOK / "working-copy" / "S01-morning-alarm.md"
    rc_proof = main(["audio", "proof", str(s01), "--json"])
    proof_res = json.loads(capsys.readouterr().out)
    assert rc_proof == (0 if proof_res["ok"] else 1)


def test_error_exit_codes_on_invalid_book_and_lint_failure(tmp_path: Path, capsys):
    rc_missing = main(["status", str(tmp_path / "does-not-exist")])
    assert rc_missing != 0
    err_text = capsys.readouterr().err
    assert "error:" in err_text

    book_copy = _copy_fixture_book(tmp_path)
    plan_path = book_copy / "story-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["acts"][0]["beats"]["climax"] = ""
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")

    rc_lint = main(["plan", "lint", str(book_copy), "--json"])
    assert rc_lint == 1
    lint_res = json.loads(capsys.readouterr().out)
    assert lint_res["ok"] is False

    rc_check = main(["check", str(book_copy), "--json"])
    assert rc_check == 1
    chk_res = json.loads(capsys.readouterr().out)
    assert chk_res["ok"] is False
