"""Cross-scene and cross-chapter verbatim echo & bleed detector."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from ._common import is_structural_line, resolve_prose_files, scene_label, strip_frontmatter

_WORD_RE = re.compile(r"[a-z']+")

_DEFAULT_STOPWORDS = {
    "i", "the", "a", "an", "and", "but", "or", "of", "in", "on", "at", "to",
    "for", "with", "by", "from", "as", "it", "is", "was", "were", "be", "been",
    "had", "has", "have", "she", "he", "they", "we", "you", "her", "his", "their",
    "my", "our", "your", "that", "this", "there", "then", "not", "no", "so", "if",
}

_DIALOGUE_FILLER_GRAMS = {
    "i don't know what you",
    "what are you talking about",
    "i don't think so",
    "thank you very much for",
    "do you know what i",
    "i didn't know what to",
    "you know what i mean",
}


def _tokenize_with_lines(text: str) -> list[tuple[str, int]]:
    body, offset = strip_frontmatter(text)
    tokens: list[tuple[str, int]] = []
    for line_no, line in enumerate(body.splitlines(), 1):
        if is_structural_line(line):
            continue
        for tok in _WORD_RE.findall(line.lower()):
            tokens.append((tok, line_no + offset))
    return tokens


def _walk_strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _walk_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_strings(v)


def _book_exclusions(book_root: Path | None, min_ngram: int) -> tuple[set[str], set[str]]:
    """Return (excluded_ngrams, extra_stopwords) from book canon and scrub-config."""
    excluded: set[str] = set(_DIALOGUE_FILLER_GRAMS)
    stopwords: set[str] = set(_DEFAULT_STOPWORDS)
    if book_root is None:
        return excluded, stopwords

    def add_text_grams(s: str) -> None:
        toks = _WORD_RE.findall(s.lower())
        for i in range(len(toks) - min_ngram + 1):
            excluded.add(" ".join(toks[i: i + min_ngram]))

    canon_path = book_root / "canon.json"
    if canon_path.is_file():
        try:
            canon = json.loads(canon_path.read_text(encoding="utf-8"))
            for s in _walk_strings(canon.get("document_contents", {})):
                add_text_grams(s)
        except (OSError, json.JSONDecodeError):
            pass

    cfg_path = book_root / "scrub-config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            for w in cfg.get("stop_ngram_names", []):
                if isinstance(w, str) and w:
                    stopwords.add(w.lower())
            for entry in cfg.get("bleed_ok", []):
                g = entry.get("gram") if isinstance(entry, dict) else entry
                if isinstance(g, str) and g:
                    add_text_grams(g)
            for entry in cfg.get("long_echo_ok", []):
                g = entry.get("run") if isinstance(entry, dict) else entry
                if isinstance(g, str) and g:
                    add_text_grams(g)
        except (OSError, json.JSONDecodeError):
            pass

    return excluded, stopwords


def check_bleed(
    paths_or_book: str | Path | list[Path],
    *,
    min_ngram: int = 5,
    stopwords: set[str] | list[str] | None = None,
) -> dict[str, Any]:
    """Detect verbatim >=min_ngram-word echoes shared across different scenes/chapters."""
    files, book_root = resolve_prose_files(paths_or_book)
    excluded_grams, stop_set = _book_exclusions(book_root, min_ngram)
    if stopwords:
        stop_set |= {w.lower() for w in stopwords}

    # Map gram -> {file_idx: [start_token_idx, ...]}
    gram_hits: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    file_tokens: list[list[tuple[str, int]]] = []
    file_labels: list[str] = []

    for f_idx, path in enumerate(files):
        if not path.is_file():
            continue
        toks = _tokenize_with_lines(path.read_text(encoding="utf-8"))
        file_tokens.append(toks)
        file_labels.append(scene_label(path))
        words_only = [w for w, _ in toks]
        for i in range(len(words_only) - min_ngram + 1):
            window = words_only[i: i + min_ngram]
            gram = " ".join(window)
            if gram in excluded_grams:
                continue
            if all(w in stop_set for w in window):
                continue
            gram_hits[gram][f_idx].append(i)

    # Keep n-grams appearing in >= 2 distinct files.
    shared: dict[str, dict[int, list[int]]] = {
        g: locs for g, locs in gram_hits.items() if len(locs) >= 2
    }

    # Collapse overlapping 1-word-shifted grams sharing the exact same file-set into maximal phrases.
    # For each file, merge adjacent shared-gram positions belonging to the same co-occurring file group.
    seen_runs: set[tuple[str, tuple[int, ...]]] = set()
    echoes: list[dict[str, Any]] = []

    for f_idx, toks in enumerate(file_tokens):
        words_only = [w for w, _ in toks]
        # Positions i in file f_idx that start a shared n-gram -> frozenset of co-occurring files
        pos_groups: dict[int, tuple[int, ...]] = {}
        for i in range(len(words_only) - min_ngram + 1):
            gram = " ".join(words_only[i: i + min_ngram])
            if gram in shared:
                pos_groups[i] = tuple(sorted(shared[gram].keys()))

        if not pos_groups:
            continue

        positions = sorted(pos_groups)
        idx = 0
        while idx < len(positions):
            start_pos = positions[idx]
            group = pos_groups[start_pos]
            end_pos = start_pos
            while idx + 1 < len(positions) and positions[idx + 1] == end_pos + 1 and pos_groups[positions[idx + 1]] == group:
                idx += 1
                end_pos = positions[idx]
            phrase = " ".join(words_only[start_pos: end_pos + min_ngram])
            dedup_key = (phrase, group)
            if dedup_key not in seen_runs:
                seen_runs.add(dedup_key)
                occurrences: list[dict[str, Any]] = []
                # Find line numbers across all files in group where this full phrase occurs
                phrase_toks = phrase.split()
                plen = len(phrase_toks)
                for gf_idx in group:
                    gwords = [w for w, _ in file_tokens[gf_idx]]
                    for pos in range(len(gwords) - plen + 1):
                        if gwords[pos: pos + plen] == phrase_toks:
                            occurrences.append({
                                "file": file_labels[gf_idx],
                                "line": file_tokens[gf_idx][pos][1],
                            })
                            break
                echoes.append({
                    "phrase": phrase,
                    "word_count": plen,
                    "files": [file_labels[g] for g in group],
                    "occurrences": occurrences,
                })
            idx += 1

    echoes.sort(key=lambda e: (-e["word_count"], e["phrase"]))
    return {
        "ok": len(echoes) == 0,
        "min_ngram": min_ngram,
        "files_checked": [str(p) for p in files],
        "echoes": echoes,
    }


def format_bleed(report: dict[str, Any]) -> str:
    """Format a check_bleed report into human-readable lines."""
    echoes = report.get("echoes", [])
    n_files = len(report.get("files_checked", []))
    min_n = report.get("min_ngram", 5)
    if not echoes:
        return f"PASS: 0 cross-scene echoes (>= {min_n} words) across {n_files} file(s)."
    lines = [
        f"BLEED: {len(echoes)} shared phrase echo(es) (>= {min_n} words) across {n_files} file(s):",
    ]
    for echo in echoes:
        locs = ", ".join(f"{o['file']}:L{o['line']}" for o in echo.get("occurrences", []))
        lines.append(f'  [{echo["word_count"]}w] "{echo["phrase"]}" -> {locs}')
    return "\n".join(lines)
