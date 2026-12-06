"""Book-wide and per-scene content-word frequency & spike analyzer."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from ._common import is_structural_line, resolve_prose_files, scene_label, strip_frontmatter

_TOKEN_RE = re.compile(r"[a-z']+")

_STOPWORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "say", "her", "she", "will", "one", "all", "would",
    "there", "their", "what", "out", "about", "who", "get", "which", "when",
    "make", "can", "like", "time", "just", "him", "know", "take", "into",
    "your", "some", "could", "them", "see", "other", "than", "then", "now",
    "look", "only", "come", "its", "over", "think", "also", "back", "after",
    "use", "two", "how", "our", "work", "first", "well", "way", "even", "new",
    "want", "because", "any", "these", "give", "most", "was", "were", "had",
    "has", "are", "been", "did", "does", "done", "said", "asked", "replied",
    "answered", "told", "she'd", "he'd", "i'd", "didn't", "don't", "wasn't",
    "weren't", "hadn't", "can't", "couldn't", "wouldn't", "into", "onto",
    "upon", "around", "before", "through", "between", "under", "still", "more",
    "much", "very", "here", "where", "while", "each", "both", "such", "own",
}


def _tokenize_content(text: str) -> tuple[int, list[str]]:
    body, _ = strip_frontmatter(text)
    kept_lines = [ln for ln in body.splitlines() if not is_structural_line(ln)]
    all_toks = _TOKEN_RE.findall("\n".join(kept_lines).lower())
    content = [t for t in all_toks if len(t) >= 3 and t not in _STOPWORDS and not t.endswith("'s")]
    return len(all_toks), content


def analyze_word_heat(
    paths_or_book: str | Path | list[Path],
    *,
    top_n: int = 20,
    spike_ratio: float = 4.0,
    min_scene_count: int = 3,
    crutch_per_1000: float = 8.0,
) -> dict[str, Any]:
    """Compute book-wide and per-scene content-word counts and flag spikes and crutches."""
    files, _ = resolve_prose_files(paths_or_book)

    per_file: dict[str, dict[str, Any]] = {}
    book_counts: Counter[str] = Counter()
    total_words = 0
    total_content = 0

    for path in files:
        if not path.is_file():
            continue
        label = scene_label(path)
        n_words, content = _tokenize_content(path.read_text(encoding="utf-8"))
        brief_obj = Counter(content)
        total_words += n_words
        total_content += len(content)
        book_counts.update(brief_obj)
        per_file[label] = {
            "words": n_words,
            "content_words": len(content),
            "counts": brief_obj,
            "top_words": [{"word": w, "count": c} for w, c in brief_obj.most_common(10)],
        }

    top_words: list[dict[str, Any]] = []
    for word, count in book_counts.most_common(top_n):
        rate = (count / total_words * 1000.0) if total_words else 0.0
        top_words.append({
            "word": word,
            "count": count,
            "per_1000": round(rate, 2),
            "per_file": {lbl: info["counts"].get(word, 0) for lbl, info in per_file.items() if info["counts"].get(word, 0)},
        })

    # Detect single-scene spikes across multi-scene inputs.
    spikes: list[dict[str, Any]] = []
    if len(per_file) >= 2 and total_words > 0:
        book_baseline_floor = 1000.0 / max(total_words, 1)
        for label, info in per_file.items():
            scene_words = max(info["words"], 1)
            rest_words = total_words - info["words"]
            for word, sc_count in info["counts"].items():
                if sc_count < min_scene_count:
                    continue
                scene_rate = sc_count / scene_words * 1000.0
                rest_count = book_counts[word] - sc_count
                if rest_count > 0 and rest_words > 0:
                    baseline_rate = rest_count / rest_words * 1000.0
                else:
                    baseline_rate = book_baseline_floor
                ratio = scene_rate / max(baseline_rate, 0.01)
                if ratio >= spike_ratio:
                    spikes.append({
                        "word": word,
                        "file": label,
                        "scene_count": sc_count,
                        "book_count": book_counts[word],
                        "scene_per_1000": round(scene_rate, 2),
                        "baseline_per_1000": round(baseline_rate, 2),
                        "ratio": round(ratio, 2),
                    })
    spikes.sort(key=lambda s: (-s["ratio"], -s["scene_count"], s["word"]))

    # Flag book-wide overused crutches.
    crutches: list[dict[str, Any]] = []
    if total_words > 0:
        for word, count in book_counts.most_common():
            if count < 4:
                continue
            rate = count / total_words * 1000.0
            if rate >= crutch_per_1000:
                crutches.append({
                    "word": word,
                    "count": count,
                    "per_1000": round(rate, 2),
                })

    # Convert Counter objects to plain dicts for clean JSON serialization.
    serializable_per_file = {
        lbl: {
            "words": info["words"],
            "content_words": info["content_words"],
            "top_words": info["top_words"],
            "counts": dict(info["counts"]),
        }
        for lbl, info in per_file.items()
    }

    return {
        "files_checked": [str(p) for p in files],
        "total_words": total_words,
        "total_content_words": total_content,
        "top_words": top_words,
        "spikes": spikes,
        "crutches": crutches,
        "per_file": serializable_per_file,
    }


def format_word_heat(report: dict[str, Any]) -> str:
    """Format a word-heat analysis report for human reading."""
    lines = [
        f"WORD-HEAT — {report.get('total_words', 0)} words "
        f"({report.get('total_content_words', 0)} content) across {len(report.get('files_checked', []))} file(s)",
        "",
        "Top Content Words:",
    ]
    for entry in report.get("top_words", []):
        lines.append(f"  {entry['word']:<16} x{entry['count']:<4} ({entry['per_1000']:.2f}/1k)")

    spikes = report.get("spikes", [])
    if spikes:
        lines.append("")
        lines.append("Single-Scene Frequency Spikes:")
        for sp in spikes:
            lines.append(
                f"  {sp['file']} '{sp['word']}' x{sp['scene_count']} "
                f"({sp['scene_per_1000']:.1f}/1k vs {sp['baseline_per_1000']:.1f}/1k, {sp['ratio']:.1f}x)"
            )

    crutches = report.get("crutches", [])
    if crutches:
        lines.append("")
        lines.append("Overused Crutches:")
        for dilemma_obj in crutches:
            lines.append(f"  '{dilemma_obj['word']}' x{dilemma_obj['count']} ({dilemma_obj['per_1000']:.2f}/1k)")

    return "\n".join(lines)
