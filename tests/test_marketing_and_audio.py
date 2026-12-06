"""Tests for plotlint.marketing and plotlint.audio."""

from __future__ import annotations

import builtins
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from plotlint.audio import (
    apply_pronunciations,
    check_audio_environment,
    detect_device,
    load_pronunciations,
    proof_scene,
)
from plotlint.marketing import (
    DEFAULT_PLATFORM_LIMITS,
    check_slate,
    check_spoilers,
    collect_spoiler_rules,
    format_slate_report,
    format_spoiler_report,
    parse_frontmatter,
)

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"
BRASS_LANTERN_BOOK = (
    FIXTURE_ROOT / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"
)


# ---------------------------------------------------------------------------
# marketing.spoiler_check
# ---------------------------------------------------------------------------


def test_collect_spoiler_rules_reads_brass_lantern_dynamically():
    rules = collect_spoiler_rules([BRASS_LANTERN_BOOK])
    terms = {r["term"] for r in rules}
    assert "Julian Mercer" in terms
    assert "Mercer" in terms
    assert "forged mortgage" in terms
    assert "killer" in terms

    no_killer = collect_spoiler_rules(
        [BRASS_LANTERN_BOOK],
        standing_patterns=[(r"\bsecret\s+tunnel\b", "Standing series embargo")],
        block_killer_word=False,
    )
    no_killer_terms = {r["term"] for r in no_killer}
    assert "killer" not in no_killer_terms
    assert r"\bsecret\s+tunnel\b" in no_killer_terms


def test_spoiler_check_clean_promo_passes(tmp_path: Path):
    promo = tmp_path / "launch-promo.md"
    promo.write_text(
        "---\n"
        "title: The Brass Lantern Launch\n"
        "publish_at: 2026-06-01T14:00:00Z\n"
        "social:\n"
        "  - platform: x\n"
        '    text: "An engraved lantern turns up in Alder Bay before the Thursday vote."\n'
        "---\n"
        "Librarian Nora Hale follows a cold harbor trail before Thursday's council vote.\n",
        encoding="utf-8",
    )

    report = check_spoilers([promo], book_roots=[BRASS_LANTERN_BOOK])
    assert report["ok"] is True
    assert report["files_checked"] == 1
    assert report["hits"] == []
    assert "PASS" in format_spoiler_report(report)


def test_spoiler_check_flags_leaks_with_exact_file_and_line_and_respects_allow(tmp_path: Path):
    promo = tmp_path / "leaky-promo.md"
    promo.write_text(
        "---\n"
        "title: Behind the Mystery\n"
        "publish_at: 2026-06-01T14:00:00Z\n"
        "social:\n"
        "  - platform: threads\n"
        '    text: "Watch Julian Mercer panic at the town hall!"\n'
        "---\n"
        "Nora confronts the truth.\n"
        "Wait until you read about the forged mortgage on East Pier.\n",
        encoding="utf-8",
    )

    report = check_spoilers([promo], book_roots=[BRASS_LANTERN_BOOK])
    assert report["ok"] is False
    assert report["files_checked"] == 1
    assert len(report["hits"]) == 2

    by_term = {h["term"]: h for h in report["hits"]}
    assert by_term["Julian Mercer"]["file"] == str(promo)
    assert by_term["Julian Mercer"]["line"] == 6
    assert by_term["forged mortgage"]["file"] == str(promo)
    assert by_term["forged mortgage"]["line"] == 9

    formatted = format_spoiler_report(report)
    assert "FAIL" in formatted
    assert ":L6:" in formatted
    assert ":L9:" in formatted

    # Allow both terms via filename / path exemptions.
    allowed_report = check_spoilers(
        [promo],
        book_roots=[BRASS_LANTERN_BOOK],
        allow={
            (promo.name, "Julian Mercer"),
            (str(promo), "forged mortgage"),
        },
    )
    assert allowed_report["ok"] is True
    assert allowed_report["hits"] == []


# ---------------------------------------------------------------------------
# marketing.slate_check
# ---------------------------------------------------------------------------


def test_parse_frontmatter_yaml_and_json_fallback():
    yaml_doc = (
        "---\n"
        'title: "Launch Day: Coastal Dispatch"\n'
        "publish_at: 2026-07-15T12:00:00Z\n"
        "featured: true\n"
        "tags:\n"
        "  - mystery\n"
        "  - launch\n"
        "social:\n"
        "  - platform: x\n"
        '    text: "Out today!"\n'
        "    post_at: 2026-07-15T13:00:00Z\n"
        "---\n"
        "Body paragraph here.\n"
    )
    fm, body = parse_frontmatter(yaml_doc)
    assert fm is not None
    assert fm["title"] == "Launch Day: Coastal Dispatch"
    assert fm["publish_at"] == "2026-07-15T12:00:00Z"
    assert fm["featured"] is True
    assert fm["tags"] == ["mystery", "launch"]
    assert fm["social"] == [
        {"platform": "x", "text": "Out today!", "post_at": "2026-07-15T13:00:00Z"}
    ]
    assert body == "Body paragraph here.\n"

    json_doc = (
        "---\n"
        '{"title": "JSON Post", "publish_at": "2026-07-15T12:00:00Z", "draft": false}\n'
        "---\n"
        "Body.\n"
    )
    jfm, jbody = parse_frontmatter(json_doc)
    assert jfm == {"title": "JSON Post", "publish_at": "2026-07-15T12:00:00Z", "draft": False}
    assert jbody == "Body.\n"

    bad_fm, _ = parse_frontmatter("No frontmatter here.\n")
    assert bad_fm is None


def test_slate_check_valid_blog_newsletter_and_promo(tmp_path: Path):
    blog = tmp_path / "blog.md"
    blog.write_text(
        "---\n"
        "title: Writing Coastal Mysteries\n"
        "publish_at: 2026-08-01T15:00:00Z\n"
        "social:\n"
        "  - platform: bluesky\n"
        '    text: "New essay on setting in {{book_title}}."\n'
        "    post_at: 2026-08-01T15:30:00Z\n"
        "  - platform: x\n"
        '    text: "Read the new essay at {{site_url}}"\n'
        "---\n"
        "Read more about {{book_title}}.\n",
        encoding="utf-8",
    )
    newsletter = tmp_path / "newsletter.md"
    newsletter.write_text(
        "---\n"
        "title: August Reader Dispatch\n"
        "publish_at: 2026-08-05T10:00:00Z\n"
        "send_at: 2026-08-05T11:00:00Z\n"
        "platforms:\n"
        "  threads:\n"
        '    text: "August newsletter drops today! {{site_url}}"\n'
        "    post_at: 2026-08-05T11:15:00Z\n"
        "---\n"
        "Welcome back, readers.\n",
        encoding="utf-8",
    )

    report = check_slate(
        [blog, newsletter],
        known_tokens={"book_title", "site_url"},
    )
    assert report["ok"] is True
    assert report["files_checked"] == 2
    assert report["errors"] == []
    assert "PASS" in format_slate_report(report)


def test_slate_check_catches_missing_fields_bad_timestamps_limits_and_tokens(tmp_path: Path):
    assert DEFAULT_PLATFORM_LIMITS["x"] == 280
    assert DEFAULT_PLATFORM_LIMITS["threads"] == 500

    missing_pub = tmp_path / "missing-pub.md"
    missing_pub.write_text(
        "---\n"
        "title: No Publish Time\n"
        "---\n"
        "Body.\n",
        encoding="utf-8",
    )

    bad_ts = tmp_path / "bad-ts.md"
    bad_ts.write_text(
        "---\n"
        "title: Bad Timestamp\n"
        "publish_at: 2026-02-30T12:00:00Z\n"
        "send_at: 2026-08-01\n"
        "social:\n"
        "  - platform: bluesky\n"
        '    text: "Check {{unknown_cta}}"\n'
        "    post_at: 2026-08-01T12:00:00\n"
        "---\n"
        "Body.\n",
        encoding="utf-8",
    )

    over_limit = tmp_path / "over-limit.md"
    x_text = "x" * 281
    threads_text = "t" * 501
    over_limit.write_text(
        "---\n"
        "title: Over Limit Social\n"
        "publish_at: 2026-08-01T12:00:00Z\n"
        "social:\n"
        "  - platform: x\n"
        f'    text: "{x_text}"\n'
        "  - platform: threads\n"
        f'    text: "{threads_text}"\n'
        "---\n"
        "Body.\n",
        encoding="utf-8",
    )

    report = check_slate(
        [missing_pub, bad_ts, over_limit],
        known_tokens={"site_url"},
    )
    assert report["ok"] is False
    assert report["files_checked"] == 3

    codes = [e["code"] for e in report["errors"]]
    assert "missing-field" in codes
    assert codes.count("invalid-timestamp") == 3
    assert codes.count("char-limit") == 2
    assert "unknown-token" in codes

    platforms_flagged = {e.get("platform") for e in report["errors"] if e["code"] == "char-limit"}
    assert platforms_flagged == {"x", "threads"}
    assert "FAIL" in format_slate_report(report)

    # Custom higher platform limits override defaults cleanly.
    relaxed = check_slate(
        [over_limit],
        platform_limits={"x": 300, "threads": 600},
    )
    assert relaxed["ok"] is True


# ---------------------------------------------------------------------------
# audio.phoneticize
# ---------------------------------------------------------------------------


def test_phoneticize_loads_and_applies_whole_word_substitutions(tmp_path: Path):
    ws = tmp_path / "ws"
    series = ws / "series" / "harbor-tales"
    book = series / "books" / "01-fog-bell"
    (book / "working-copy").mkdir(parents=True)
    (ws / "plotlint.json").write_text('{"schema_version": 1}', encoding="utf-8")
    (series / "series.json").write_text('{"slug": "harbor-tales"}', encoding="utf-8")
    (book / "story-plan.json").write_text('{"schema_version": 2}', encoding="utf-8")

    (series / "pronunciation.json").write_text(
        json.dumps({"quayside": "keyside", "Hollis": "HAW-lis", "reed": "reed-VAL"}),
        encoding="utf-8",
    )
    (book / "pronunciation.json").write_text(
        json.dumps({"pronunciations": {"reed": "RAYD", "Alder": "AWL-der"}}),
        encoding="utf-8",
    )

    mapping = load_pronunciations(book)
    assert mapping == {
        "quayside": "keyside",
        "Hollis": "HAW-lis",
        "reed": "RAYD",
        "Alder": "AWL-der",
    }

    sample = (
        "Along the quayside, Quayside lanterns lit the greed of reeds near Reed. "
        "Alder stood beside Alders while Hollis spoke."
    )
    out = apply_pronunciations(sample, mapping)
    assert "Along the keyside, Keyside lanterns" in out
    assert "greed" in out  # substring inside 'greed' NOT corrupted
    assert "reeds" in out  # plural 'reeds' NOT corrupted
    assert "near RAYD." in out
    assert "AWL-der stood beside Alders" in out
    assert "while HAW-lis spoke." in out


# ---------------------------------------------------------------------------
# audio.proof
# ---------------------------------------------------------------------------


def test_audio_proof_diagnostics_without_optional_libraries(tmp_path: Path, monkeypatch):
    # Force torch to appear absent so detect_device() cleanly returns "cpu".
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "torch":
            raise ImportError("torch not installed")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    assert detect_device() == "cpu"

    # Simulate no optional TTS packages installed and verify structured diagnostics.
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: None)
    monkeypatch.setattr("shutil.which", lambda _cmd: None)

    env = check_audio_environment()
    assert env["ok"] is False
    assert env["device"] == "cpu"
    assert env["available_backends"] == []
    assert env["backends"] == {"kokoro": False, "audiblez": False, "chatterbox": False}
    assert env["espeak_ng"] is False
    assert env["install_hint"] == "pip install plotlint[audio]"

    scene = tmp_path / "S01-opening.md"
    scene.write_text("---\ntitle: Opening\n---\nNora walked along the pier.\n", encoding="utf-8")

    result = proof_scene(scene)
    assert result["ok"] is False
    assert result["status"] == "missing_dependencies"
    assert "pip install plotlint[audio]" in result["message"]
    assert result["word_count"] == 5

    # Also verify detect_device handles mps/cuda cleanly when torch is present.
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(builtins, "__import__", real_import)
    assert detect_device() == "mps"
