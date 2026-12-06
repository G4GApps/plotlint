"""Prose pacing, paragraph ceiling, sentence length, and rhythm diagnostics."""

from __future__ import annotations

import re
import statistics
from pathlib import Path
from typing import Any

from ._common import is_structural_line, resolve_prose_files, scene_label, split_paragraphs, split_sentences, strip_frontmatter

_DIALOGUE_LINE_RE = re.compile(r'[“"][^”"]+[”"]')
_DIALOGUE_TAG_RE = re.compile(
    r"\b(?:said|asked|replied|answered|muttered|whispered|called|added|noted|murmured)\b",
    re.IGNORECASE,
)


def check_ceilings(
    paths_or_book: str | Path | list[Path],
    *,
    max_para_words: int = 220,
    max_sentence_words: int = 75,
    min_sentence_cv: float = 0.25,
    max_tag_streak: int = 3,
) -> dict[str, Any]:
    """Flag oversized paragraphs, runaway sentences, flat monotony, and dialogue-tag streaks."""
    files, _ = resolve_prose_files(paths_or_book)

    findings: list[dict[str, Any]] = []
    all_sentence_lengths: list[int] = []
    per_file_stats: dict[str, dict[str, Any]] = {}

    for path in files:
        if not path.is_file():
            continue
        label = scene_label(path)
        body, offset = strip_frontmatter(path.read_text(encoding="utf-8"))
        blocks = split_paragraphs(body)

        file_sent_lengths: list[int] = []
        tag_streak = 0
        streak_start_line = 0

        def flush_streak() -> None:
            nonlocal tag_streak, streak_start_line
            if tag_streak > max_tag_streak:
                findings.append({
                    "kind": "DIALOGUE-TAG-STREAK",
                    "file": label,
                    "line": streak_start_line,
                    "value": tag_streak,
                    "threshold": max_tag_streak,
                    "detail": f"{tag_streak} consecutive tagged dialogue paragraphs (> {max_tag_streak})",
                })
            tag_streak = 0
            streak_start_line = 0

        for start_line, block in blocks:
            if is_structural_line(block):
                flush_streak()
                continue

            real_line = start_line + offset
            para_words = len(block.split())
            if para_words > max_para_words:
                findings.append({
                    "kind": "OVERSIZED-PARAGRAPH",
                    "file": label,
                    "line": real_line,
                    "value": para_words,
                    "threshold": max_para_words,
                    "detail": f"paragraph has {para_words} words (> {max_para_words})",
                })

            has_quote = bool(_DIALOGUE_LINE_RE.search(block))
            has_tag = bool(_DIALOGUE_TAG_RE.search(block))
            if has_quote and has_tag:
                if tag_streak == 0:
                    streak_start_line = real_line
                tag_streak += 1
            else:
                flush_streak()

            sents = split_sentences(block)
            para_lengths: list[int] = []
            for sent in sents:
                w = len(sent.split())
                file_sent_lengths.append(w)
                all_sentence_lengths.append(w)
                para_lengths.append(w)
                if w > max_sentence_words:
                    findings.append({
                        "kind": "RUNAWAY-SENTENCE",
                        "file": label,
                        "line": real_line,
                        "value": w,
                        "threshold": max_sentence_words,
                        "detail": f"sentence has {w} words (> {max_sentence_words}): {sent[:70]}",
                    })

            if len(para_lengths) >= 5:
                p_mean = statistics.mean(para_lengths)
                p_cv = (statistics.pstdev(para_lengths) / p_mean) if p_mean > 0 else 0.0
                if p_cv < min_sentence_cv:
                    findings.append({
                        "kind": "FLAT-RHYTHM",
                        "file": label,
                        "line": real_line,
                        "value": round(p_cv, 3),
                        "threshold": min_sentence_cv,
                        "detail": f"paragraph sentence CV {p_cv:.2f} (< {min_sentence_cv:.2f}) across {len(para_lengths)} sentences",
                    })

        flush_streak()

        if len(file_sent_lengths) >= 5:
            f_mean = statistics.mean(file_sent_lengths)
            f_cv = (statistics.pstdev(file_sent_lengths) / f_mean) if f_mean > 0 else 0.0
            if f_cv < min_sentence_cv:
                findings.append({
                    "kind": "FLAT-RHYTHM",
                    "file": label,
                    "line": 0,
                    "value": round(f_cv, 3),
                    "threshold": min_sentence_cv,
                    "detail": f"scene sentence CV {f_cv:.2f} (< {min_sentence_cv:.2f}) across {len(file_sent_lengths)} sentences",
                })
        else:
            f_mean = statistics.mean(file_sent_lengths) if file_sent_lengths else 0.0
            f_cv = (statistics.pstdev(file_sent_lengths) / f_mean) if file_sent_lengths and f_mean > 0 else 0.0

        per_file_stats[label] = {
            "sentences": len(file_sent_lengths),
            "mean_sentence_words": round(f_mean, 2),
            "sentence_cv": round(f_cv, 3),
            "max_sentence_words": max(file_sent_lengths, default=0),
        }

    # Book-wide ceiling-sitting diagnostic band around max_sentence_words.
    band = max(1, max_sentence_words // 10)
    under = sum(1 for w in all_sentence_lengths if max_sentence_words - band + 1 <= w <= max_sentence_words)
    over = sum(1 for w in all_sentence_lengths if max_sentence_words < w <= max_sentence_words + band)
    under_over_ratio = round(under / over, 2) if over else (float("inf") if under else 0.0)

    return {
        "ok": len(findings) == 0,
        "files_checked": [str(p) for p in files],
        "thresholds": {
            "max_para_words": max_para_words,
            "max_sentence_words": max_sentence_words,
            "min_sentence_cv": min_sentence_cv,
            "max_tag_streak": max_tag_streak,
        },
        "findings": findings,
        "per_file": per_file_stats,
        "ceiling_pressure": {
            "total_sentences": len(all_sentence_lengths),
            "band_words": band,
            "under_ceiling": under,
            "over_ceiling": over,
            "under_over_ratio": under_over_ratio,
        },
    }


def format_ceilings(report: dict[str, Any]) -> str:
    """Format a check_ceilings report for human reading."""
    findings = report.get("findings", [])
    cp = report.get("ceiling_pressure", {})
    n_files = len(report.get("files_checked", []))
    header = (
        f"CEILINGS ({'PASS' if report.get('ok') else 'FLAGGED'}): "
        f"{len(findings)} finding(s) across {n_files} file(s), "
        f"{cp.get('total_sentences', 0)} sentences"
    )
    if not findings:
        return header
    lines = [header]
    for f in findings:
        loc = f"L{f['line']}" if f.get("line") else "scene"
        lines.append(f"  [{f['kind']}] {f['file']} {loc}: {f['detail']}")
    return "\n".join(lines)
