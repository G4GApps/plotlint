"""Comprehensive tests for the plotlint.prose package."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from plotlint.prose import (
    analyze_word_heat,
    audit_prose,
    check_bleed,
    check_ceilings,
    check_name,
    draw_names,
    format_bleed,
    format_ceilings,
    format_scrub_report,
    format_word_heat,
    levenshtein,
    metaphone,
    resolve_scrub_config,
    scrub_book,
    scrub_text,
    soundex,
    strip_frontmatter,
)

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"
BRASS_LANTERN_BOOK = (
    FIXTURE_ROOT / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"
)


# ---------------------------------------------------------------------------
# scrub.py: clean pass on brass-lantern & config resolution
# ---------------------------------------------------------------------------


def test_brass_lantern_scrub_book_clean():
    report = scrub_book(BRASS_LANTERN_BOOK, tense="past")
    assert report["ok"] is True
    assert report["hits"] == []
    assert report["stats"]["files"] == 6
    assert report["stats"]["words"] > 900
    formatted = format_scrub_report(report)
    assert "PASS" in formatted


def test_resolve_scrub_config_composes_rule_chain(tmp_path: Path):
    ws = tmp_path / "ws"
    univ = ws / "authors" / "clara" / "universe"
    series = ws / "series" / "harbor"
    book = series / "books" / "01-first"
    (book / "working-copy").mkdir(parents=True)
    univ.mkdir(parents=True)

    (ws / "plotlint.json").write_text('{"schema_version": 1}', encoding="utf-8")
    (ws / "authors" / "clara" / "author.json").write_text('{"slug": "clara"}', encoding="utf-8")
    (univ / "universe-scrub.json").write_text(
        json.dumps({
            "banned_names": ["Old Town Name"],
            "ruling_watch": [{"pattern": r"\buniverse_ban\b", "note": "universe rule"}],
        }),
        encoding="utf-8",
    )
    (series / "series.json").write_text(
        json.dumps({"slug": "harbor", "author": "clara"}),
        encoding="utf-8",
    )
    (series / "series-scrub.json").write_text(
        json.dumps({
            "banned_names": ["Series Old Name"],
            "ruling_watch": [{"pattern": r"\bseries_ban\b", "note": "series rule"}],
        }),
        encoding="utf-8",
    )
    (book / "story-plan.json").write_text('{"schema_version": 2}', encoding="utf-8")
    (book / "scrub-config.json").write_text(
        json.dumps({
            "style_packs": ["universal", "plain-spoken"],
            "banned_names": ["Book Old Name"],
            "ruling_watch": [{"pattern": r"\bbook_ban\b", "note": "book rule"}],
        }),
        encoding="utf-8",
    )
    scene = book / "working-copy" / "S01-start.md"
    scene.write_text("Clean opening line.", encoding="utf-8")

    cfg = resolve_scrub_config(scene)
    assert cfg["style_packs"] == ["universal", "plain-spoken"]
    assert cfg["banned_names"] == ["Old Town Name", "Series Old Name", "Book Old Name"]
    ruling_pats = [r["pattern"] for r in cfg["ruling_watch"]]
    assert r"\buniverse_ban\b" in ruling_pats
    assert r"\bseries_ban\b" in ruling_pats
    assert r"\bbook_ban\b" in ruling_pats


# ---------------------------------------------------------------------------
# scrub.py: strip_frontmatter & line numbers
# ---------------------------------------------------------------------------


def test_strip_frontmatter_preserves_line_numbers():
    raw = (
        "---\n"
        "title: Harbor Morning\n"
        "pov: Nora\n"
        "---\n"
        "Nora walked down to the pier.\n"
        "It was a lovely morning.\n"
    )
    stripped, offset = strip_frontmatter(raw)
    assert offset == 4
    assert stripped.startswith("Nora walked")

    cfg = resolve_scrub_config(BRASS_LANTERN_BOOK)
    res = scrub_text(raw, cfg, strip_yaml=True)
    assert not res["ok"]
    adj_hits = [h for h in res["hits"] if h["rule"] == "UNEARNED-ADJ"]
    assert len(adj_hits) == 1
    assert adj_hits[0]["line"] == 6


# ---------------------------------------------------------------------------
# scrub.py: seeded violations & whitelists
# ---------------------------------------------------------------------------


def test_seeded_hard_violations_and_whitelists(tmp_path: Path):
    cfg = resolve_scrub_config(BRASS_LANTERN_BOOK)

    # KILL-LIST
    res = scrub_text("She released a breath she did not mean to hold.", cfg)
    assert any(h["rule"] == "KILL-LIST" for h in res["hits"])

    # REVEAL-CADENCE
    res = scrub_text("The ledger wasn't just old, it was altered.", cfg)
    assert any(h["rule"] == "REVEAL-CADENCE" for h in res["hits"])

    # EMOTION-NAMING
    res = scrub_text("Nora felt a pang of dread at the counter.", cfg)
    assert any(h["rule"] == "EMOTION-NAMING" for h in res["hits"])

    # QUESTION-TAG
    res = scrub_text('"Where is the ledger?" she said.', cfg)
    assert any(h["rule"] == "QUESTION-TAG" for h in res["hits"])

    res_split = scrub_text('"Where did you put it," Miles said, "before noon?"', cfg)
    assert any(h["rule"] == "QUESTION-TAG" for h in res_split["hits"])

    res_asked = scrub_text('"Where is the ledger?" she asked.', cfg)
    assert not any(h["rule"] == "QUESTION-TAG" for h in res_asked["hits"])

    # PLAIN-SPEECH: BARE-NUMERAL + REFERENTLESS-ORDINAL + elliptical_banned
    res_num = scrub_text("The pressure reading was a seven.", cfg)
    assert any(h["rule"] == "PLAIN-SPEECH" and "BARE-NUMERAL" in h["note"] for h in res_num["hits"])

    # Dialogue bare numeral is exempt
    res_dlg_num = scrub_text('"The reading was a seven," Miles said.', cfg)
    assert not any(h["rule"] == "PLAIN-SPEECH" for h in res_dlg_num["hits"])

    # Referentless ordinal (no nouns in window or repeated nouns in paragraph)
    res_ord = scrub_text("She picked the first one.", cfg)
    assert any(h["rule"] == "PLAIN-SPEECH" and "REFERENTLESS-ORDINAL" in h["note"] for h in res_ord["hits"])

    # Ordinal with noun referent passes cleanly
    res_ord_ok = scrub_text("Three brass lanterns sat on the bench. She picked the first one.", cfg)
    assert not any(h["rule"] == "PLAIN-SPEECH" for h in res_ord_ok["hits"])

    # DUP-PHRASE (3+ word immediate repetition) + dup_phrase_ok
    res_dup = scrub_text("He checked the receipt with dates included, with dates included, before closing.", cfg)
    assert any(h["rule"] == "DUP-PHRASE" for h in res_dup["hits"])

    cfg_dup_ok = {**cfg, "dup_phrase_ok": [r"with dates included, with dates included"]}
    res_dup_ok = scrub_text("He checked the receipt with dates included, with dates included, before closing.", cfg_dup_ok)
    assert not any(h["rule"] == "DUP-PHRASE" for h in res_dup_ok["hits"])

    # elliptical_banned + plain_speech_ok
    cfg_ellip = {
        **cfg,
        "elliptical_banned": [{"pattern": r"\bsame as ever\b", "note": "elided comparison"}],
    }
    res_ellip = scrub_text("The ledger looked same as ever on the table.", cfg_ellip)
    assert any(h["rule"] == "PLAIN-SPEECH" and "elided comparison" in h["note"] for h in res_ellip["hits"])
    cfg_ellip_ok = {**cfg_ellip, "plain_speech_ok": [r"looked same as ever"]}
    res_ellip_ok = scrub_text("The ledger looked same as ever on the table.", cfg_ellip_ok)
    assert not any(h["rule"] == "PLAIN-SPEECH" for h in res_ellip_ok["hits"])

    # UNEARNED-ADJ & approved_literals whitelist
    res_adj = scrub_text("The harbor cottage looked quaint in the morning sun.", cfg)
    assert any(h["rule"] == "UNEARNED-ADJ" for h in res_adj["hits"])

    cfg_whitelisted = {
        **cfg,
        "approved_literals": [{"watch": r"\bquaint\b", "context": r"morning sun"}],
    }
    res_adj_ok = scrub_text("The harbor cottage looked quaint in the morning sun.", cfg_whitelisted)
    assert not any(h["rule"] == "UNEARNED-ADJ" for h in res_adj_ok["hits"])


def test_britishism_gate_respects_style_pack_selection(tmp_path: Path):
    cfg_us = resolve_scrub_config(BRASS_LANTERN_BOOK)
    res_us = scrub_text("She waited in the queue for a fortnight whilst rain fell.", cfg_us)
    brit_hits = [h for h in res_us["hits"] if h["rule"] == "BRITISHISM"]
    assert len(brit_hits) >= 3

    # Omit en-us from style_packs -> Britishisms are cleanly allowed.
    no_us_cfg_path = tmp_path / "scrub-config.json"
    no_us_cfg_path.write_text(
        json.dumps({"style_packs": ["universal", "plain-spoken"]}),
        encoding="utf-8",
    )
    cfg_no_us = resolve_scrub_config(tmp_path, explicit_config=no_us_cfg_path)
    res_no_us = scrub_text("She waited in the queue for a fortnight whilst rain fell.", cfg_no_us)
    assert not any(h["rule"] == "BRITISHISM" for h in res_no_us["hits"])


def test_additional_craft_gates_and_advisories(tmp_path: Path):
    cfg = resolve_scrub_config(BRASS_LANTERN_BOOK)

    # SELF-ANNOUNCE, MIRROR-PAIR, COMMA-TAIL, NOUN-ECHO
    sample = (
        "She would come to regret it before dark.\n"
        "They don't build for tourists. They build for locals.\n"
        "Nora locked the gate, a habit learned over twenty winters.\n"
        "The brass latch was loose, and the latch was cold.\n"
        '"Move faster," he said angrily.\n'
        '"I doubt that," she quipped.\n'
        "The scent of tar, brine, and cedar filled the shed.\n"
        "Nora whispered to Miles. Then she whispered again. Wait—she whispered thrice.\n"
        "One—two—three dashes here.\n"
    )
    res = scrub_text(sample, cfg)
    rules = {h["rule"] for h in res["hits"]}
    assert "SELF-ANNOUNCE" in rules
    assert "MIRROR-PAIR" in rules
    assert "COMMA-TAIL" in rules
    assert "NOUN-ECHO" in rules
    assert "ADVERB-TAG" in rules
    assert "ORNAMENTAL-TAG" in rules
    assert "SENSORY-TRIAD" in rules
    assert "LIMITED-TAG" in rules
    assert "EM-DASH" in rules

    # CANON-NAME from brass-lantern universe-scrub.json
    res_canon = scrub_text("She mailed the parcel to Old Harbor Name.", cfg)
    assert any(h["rule"] == "CANON-NAME" for h in res_canon["hits"])

    # STYLE-RULING from plain-spoken
    res_ruling = scrub_text("The morning wanted patience and steady hands.", cfg)
    assert any(h["rule"] == "STYLE-RULING" for h in res_ruling["hits"])

    # Advisory reports do NOT fail ok
    advisory_prose = (
        "The kettle refused to boil on the counter.\n"
        "It took it straight to the bench.\n"
        "Nora opened the lid, checked the dial, and set the cord aside.\n"
    )
    res_adv = scrub_text(advisory_prose, cfg)
    assert res_adv["ok"] is True
    adv_rules = {r["rule"] for r in res_adv["reports"]}
    assert "PERSONIFY-WATCH" in adv_rules
    assert "SEPARATION-WATCH" in adv_rules
    assert "GENERIC-TRIAD" in adv_rules

    # COMMA-SPLICE advisory by default, hard gate when splice_gate=True
    splice_line = "Heavy brass hinges groaned, they had rusted through the winter."
    assert scrub_text(splice_line, cfg)["ok"] is True
    assert any(r["rule"] == "COMMA-SPLICE" for r in scrub_text(splice_line, cfg)["reports"])
    res_splice = scrub_text(splice_line, {**cfg, "splice_gate": True})
    assert res_splice["ok"] is False
    assert any(h["rule"] == "COMMA-SPLICE" for h in res_splice["hits"])

    # Tense checks
    res_tense_past_aux = scrub_text("Nora is standing beside the desk while the lamp burns.", cfg, tense="past")
    assert any(h["rule"] == "TENSE" for h in res_tense_past_aux["hits"])

    res_tense_present = scrub_text("Nora walked across the floor and was angry.", cfg, tense="present")
    assert any(h["rule"] == "TENSE" for h in res_tense_present["hits"])


def test_book_level_pet_phrase_watch_words_and_splice_density(tmp_path: Path):
    book = tmp_path / "book"
    wc = book / "working-copy"
    wc.mkdir(parents=True)
    (book / "story-plan.json").write_text('{"schema_version": 2}', encoding="utf-8")
    (book / "scrub-config.json").write_text(
        json.dumps({
            "style_packs": ["universal"],
            "watch_words": {"words": ["gingerly"], "default_max": 2},
        }),
        encoding="utf-8",
    )

    scene1 = (
        "Nora stepped gingerly onto the wet timber. She lifted the brass latch gingerly.\n"
        "Heavy brass hinges groaned, they had rusted through the winter.\n"
        "Nora checked copper fittings carefully every single afternoon before sunset.\n"
        "Nora checked copper fittings carefully before locking the yard.\n"
    )
    scene2 = (
        "Miles set the crate down gingerly beside the door.\n"
        "The wooden shutters rattled loudly, they were loose on the frame.\n"
        "The outer harbor wall leaked, it was crumbling near the pilings.\n"
        "Nora checked copper fittings carefully when the tide turned.\n"
        "Nora checked copper fittings carefully after dinner.\n"
    )
    (wc / "S01-dock.md").write_text(scene1, encoding="utf-8")
    (wc / "S02-shed.md").write_text(scene2, encoding="utf-8")

    report = scrub_book(book)
    assert not report["ok"]
    book_rules = {h["rule"] for h in report["book_hits"]}
    assert "WATCH-WORDS" in book_rules
    assert "PET-PHRASE" in book_rules
    assert "SPLICE-DENSITY" in book_rules


# ---------------------------------------------------------------------------
# bleed.py
# ---------------------------------------------------------------------------


def test_bleed_detects_cross_scene_echo_and_excludes_stopwords(tmp_path: Path):
    s1 = tmp_path / "S01-one.md"
    s2 = tmp_path / "S02-two.md"
    s3 = tmp_path / "S03-three.md"

    s1.write_text(
        "Nora unlatched the oak shutters and leaned out over the misty dock.\n"
        "And it was in the cold air that she heard the bell.\n",
        encoding="utf-8",
    )
    s2.write_text(
        "Later that night she leaned out over the misty dock watching for lights.\n"
        "And it was in the cold rain that Miles arrived.\n",
        encoding="utf-8",
    )
    s3.write_text(
        "At dawn the harbor stood quiet beneath low gray clouds.\n",
        encoding="utf-8",
    )

    res = check_bleed([s1, s2, s3], min_ngram=5)
    assert not res["ok"]
    phrases = [e["phrase"] for e in res["echoes"]]
    assert any("leaned out over the misty dock" in p for p in phrases)
    # Pure stopword 5-gram "and it was in the" must NOT be flagged
    assert all(p != "and it was in the" for p in phrases)
    formatted = format_bleed(res)
    assert "BLEED" in formatted

    clean = check_bleed([s1, s3], min_ngram=5)
    assert clean["ok"] is True
    assert "PASS" in format_bleed(clean)


# ---------------------------------------------------------------------------
# word_heat.py
# ---------------------------------------------------------------------------


def test_word_heat_flags_spikes_and_crutches(tmp_path: Path):
    s1 = tmp_path / "S01-one.md"
    s2 = tmp_path / "S02-two.md"
    s3 = tmp_path / "S03-three.md"

    s1.write_text(
        "The brass lantern swung. Lantern oil pooled under the lantern glass. "
        "Another lantern hung beside the lantern rack. Five lanterns sat ready.",
        encoding="utf-8",
    )
    s2.write_text(
        "Miles walked down the gravel road past oak trees and wooden fences toward the pier.",
        encoding="utf-8",
    )
    s3.write_text(
        "Helen sorted ledger folders inside the quiet archive room until evening arrived.",
        encoding="utf-8",
    )

    report = analyze_word_heat([s1, s2, s3], top_n=10, spike_ratio=4.0)
    assert report["total_words"] > 40
    assert report["top_words"][0]["word"] == "lantern"
    assert any(sp["word"] == "lantern" and sp["file"] == "S01-one.md" for sp in report["spikes"])
    assert any(dilemma_obj["word"] == "lantern" for dilemma_obj in report["crutches"])
    formatted = format_word_heat(report)
    assert "WORD-HEAT" in formatted


# ---------------------------------------------------------------------------
# ceiling_sit.py
# ---------------------------------------------------------------------------


def test_ceiling_sit_flags_all_diagnostics_and_passes_brass_lantern(tmp_path: Path):
    clean_res = check_ceilings(BRASS_LANTERN_BOOK)
    assert clean_res["ok"] is True
    assert "PASS" in format_ceilings(clean_res)

    s1 = tmp_path / "S01-bad.md"
    oversized_para = " ".join(["Harbor"] * 230) + "."
    runaway_sent = " ".join(["timber"] * 80) + "."
    flat_para = (
        "Nora locked the heavy gate. "
        "Miles checked the wet pier. "
        "Helen sorted the old files. "
        "Owen painted the red skiff. "
        "Mercer watched the dark bay."
    )
    tag_streak = (
        '"Did you see him?" Nora asked.\n\n'
        '"Not before dawn," Miles said.\n\n'
        '"Check the slip log," Nora said.\n\n'
        '"Already done," Miles replied.\n'
    )
    s1.write_text(f"{oversized_para}\n\n{runaway_sent}\n\n{flat_para}\n\n{tag_streak}", encoding="utf-8")

    bad_res = check_ceilings([s1], max_para_words=220, max_sentence_words=75, min_sentence_cv=0.25)
    assert not bad_res["ok"]
    kinds = {f["kind"] for f in bad_res["findings"]}
    assert "OVERSIZED-PARAGRAPH" in kinds
    assert "RUNAWAY-SENTENCE" in kinds
    assert "FLAT-RHYTHM" in kinds
    assert "DIALOGUE-TAG-STREAK" in kinds
    assert "FLAGGED" in format_ceilings(bad_res)


# ---------------------------------------------------------------------------
# names.py
# ---------------------------------------------------------------------------


def test_names_phonetics_and_collisions():
    assert levenshtein("Nora", "Norah") == 1
    assert soundex("Mercer") == soundex("Merser")
    assert metaphone("Julian") == metaphone("Jillian")

    # Phonetic collision against Nora Hale
    res_nora = check_name("Norah Hayle", book_root=BRASS_LANTERN_BOOK)
    assert res_nora["ok"] is False
    assert any(c["target"] == "Nora Hale" for c in res_nora["collisions"])

    # Phonetic collision against Julian Mercer
    res_mercer = check_name("Jillian Merser", book_root=BRASS_LANTERN_BOOK)
    assert res_mercer["ok"] is False
    assert any(c["target"] == "Julian Mercer" for c in res_mercer["collisions"])

    # Banned name from universe-scrub.json
    res_banned = check_name("Old Harbor Name", book_root=BRASS_LANTERN_BOOK)
    assert res_banned["ok"] is False
    assert any(c["type"] == "banned_name" for c in res_banned["collisions"])

    # Clean non-colliding name
    res_clean = check_name("Tessa Donovan", book_root=BRASS_LANTERN_BOOK)
    assert res_clean["ok"] is True
    assert res_clean["collisions"] == []


def test_draw_names_reproducible_and_collision_free():
    draw1 = draw_names(5, gender="F", role="witness", book_root=BRASS_LANTERN_BOOK, seed=1234)
    draw2 = draw_names(5, gender="F", role="witness", book_root=BRASS_LANTERN_BOOK, seed=1234)
    assert draw1 == draw2
    assert len(draw1) == 5
    for item in draw1:
        assert item["gender"] == "F"
        assert item["role"] == "witness"
        assert check_name(item["name"], book_root=BRASS_LANTERN_BOOK)["ok"] is True

    surnames_only = draw_names(4, role="surname", book_root=BRASS_LANTERN_BOOK, seed=99)
    assert len(surnames_only) == 4
    assert all(s["role"] == "surname" for s in surnames_only)


# ---------------------------------------------------------------------------
# plain_audit.py (mocked urlopen — zero real network traffic)
# ---------------------------------------------------------------------------


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


@pytest.mark.parametrize(
    ("provider", "api_key", "expected_url_part", "response_payload"),
    [
        (
            "anthropic",
            "sk-ant-test",
            "/v1/messages",
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({
                            "findings": [
                                {
                                    "line": 1,
                                    "category": "tell-dont-show",
                                    "excerpt": "She felt nervous",
                                    "reason": "Names emotion directly",
                                    "suggestion": "Show her hands shaking",
                                }
                            ]
                        }),
                    }
                ]
            },
        ),
        (
            "gemini",
            "gm-test-key",
            ":generateContent?key=gm-test-key",
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps({
                                        "findings": [
                                            {
                                                "line": 1,
                                                "category": "dead-metaphor",
                                                "excerpt": "heart hammered",
                                                "reason": "Overused cliché",
                                                "suggestion": "Cut or show physical beat",
                                            }
                                        ]
                                    })
                                }
                            ]
                        }
                    }
                ]
            },
        ),
        (
            "openai",
            "sk-oai-test",
            "/v1/chat/completions",
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({
                                "findings": [
                                    {
                                        "line": 1,
                                        "category": "overwriting",
                                        "excerpt": "resplendent twilight",
                                        "reason": "Inflated diction",
                                        "suggestion": "dusk",
                                    }
                                ]
                            })
                        }
                    }
                ]
            },
        ),
        (
            "ollama",
            None,
            "/api/generate",
            {
                "response": json.dumps({
                    "findings": [
                        {
                            "line": 1,
                            "category": "unearned-summary",
                            "excerpt": "Everything changed forever",
                            "reason": "Teaser assertion without evidence",
                            "suggestion": "State the concrete event",
                        }
                    ]
                })
            },
        ),
    ],
)
def test_audit_prose_all_providers_mocked(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    api_key: str | None,
    expected_url_part: str,
    response_payload: dict[str, Any],
):
    captured: dict[str, Any] = {}

    def fake_urlopen(req: urllib.request.Request, timeout: int = 30) -> _FakeHTTPResponse:
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeHTTPResponse(response_payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    result = audit_prose(
        "She felt nervous in the resplendent twilight.",
        provider=provider,
        api_key=api_key,
        timeout=15,
    )
    assert result["ok"] is True
    assert result["status"] == "ok"
    assert result["provider"] == provider
    assert expected_url_part in captured["url"]
    assert captured["timeout"] == 15
    assert result["summary"]["total_findings"] == 1
    assert len(result["findings"]) == 1

    if provider == "anthropic":
        assert captured["headers"]["X-api-key"] == "sk-ant-test"
        assert "Anthropic-version" in captured["headers"]
    elif provider == "openai":
        assert captured["headers"]["Authorization"] == "Bearer sk-oai-test"


def test_audit_prose_missing_key_and_http_error_handled_cleanly(monkeypatch: pytest.MonkeyPatch):
    for env_var in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(env_var, raising=False)

    for prov in ("anthropic", "gemini", "openai"):
        res = audit_prose("Test sentence.", provider=prov)
        assert res["ok"] is False
        assert res["status"] == "error"
        assert "Missing API key" in res["error"]

    def fake_http_fail(req: urllib.request.Request, timeout: int = 30) -> Any:
        raise urllib.error.HTTPError(
            req.full_url,
            503,
            "Service Unavailable",
            {},
            io.BytesIO(b"upstream unavailable"),
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_http_fail)
    res_err = audit_prose("Test sentence.", provider="ollama")
    assert res_err["ok"] is False
    assert res_err["status"] == "error"
    assert "503" in res_err["error"]
