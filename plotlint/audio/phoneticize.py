"""Pronunciation dictionary loader and case-aware whole-word phoneticizer."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import context as ctx


def _extract_mapping(data: Any, source: Path) -> dict[str, str]:
    """Normalize supported pronunciation.json shapes into {word: phonetic_spelling}."""
    if not isinstance(data, dict):
        raise ctx.BookContextError(f"Expected JSON object in {source}")

    raw_map: dict[str, str] = {}

    if isinstance(data.get("entries"), list):
        for item in data["entries"]:
            if not isinstance(item, dict):
                continue
            word = str(item.get("word") or item.get("term") or "").strip()
            phonetic = str(item.get("phonetic") or item.get("pronunciation") or "").strip()
            if word and phonetic:
                raw_map[word] = phonetic
        return raw_map

    for container_key in ("pronunciations", "words", "entries"):
        nested = data.get(container_key)
        if isinstance(nested, dict):
            for k, v in nested.items():
                word = str(k).strip()
                phonetic = str(v).strip() if isinstance(v, str) else ""
                if word and phonetic:
                    raw_map[word] = phonetic
            return raw_map

    for k, v in data.items():
        if k in {"schema_version", "notes", "description"}:
            continue
        word = str(k).strip()
        if isinstance(v, str):
            phonetic = v.strip()
        elif isinstance(v, dict):
            phonetic = str(v.get("phonetic") or v.get("pronunciation") or "").strip()
        else:
            continue
        if word and phonetic:
            raw_map[word] = phonetic

    return raw_map


def _read_pronunciation_file(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ctx.BookContextError(f"Invalid JSON in {path}: {exc}") from exc
    return _extract_mapping(data, path)


def load_pronunciations(series_or_book_dir: str | Path) -> dict[str, str]:
    """Load optional pronunciation.json from series and/or book directories."""
    target = Path(series_or_book_dir)
    if target.is_file() and target.name == "pronunciation.json":
        return _read_pronunciation_file(target)

    merged: dict[str, str] = {}
    loaded_paths: set[Path] = set()

    def _merge(cand: Path | None) -> None:
        if cand is None:
            return
        p = cand / "pronunciation.json"
        if p.is_file():
            resolved = p.resolve()
            if resolved not in loaded_paths:
                loaded_paths.add(resolved)
                merged.update(_read_pronunciation_file(p))

    sdir = ctx.series_dir_for(target)
    _merge(sdir)

    broot = ctx.find_book_root(target)
    _merge(broot)

    direct = target.parent if target.is_file() else target
    if direct.is_dir():
        _merge(direct)

    return merged


def _adapt_case(matched: str, orig_key: str, phonetic: str) -> str:
    """Apply case-aware replacement while preserving explicit phonetic stress caps."""
    if matched == orig_key:
        return phonetic

    has_stress_caps = not (
        phonetic.islower()
        or (len(phonetic) >= 1 and phonetic[0].isupper() and phonetic[1:].islower())
    )
    if has_stress_caps:
        if matched.isupper() and len(matched) > 1:
            return phonetic.upper()
        return phonetic

    if matched.isupper() and (len(matched) > 1 or orig_key.islower()):
        return phonetic.upper()
    if matched[0].isupper() and (len(matched) == 1 or matched[1:].islower()):
        return phonetic[0].upper() + phonetic[1:].lower()
    if matched.islower():
        return phonetic.lower()
    return phonetic


def apply_pronunciations(text: str, mapping: dict[str, str]) -> str:
    """Replace whole words/phrases in text using mapping without corrupting substrings."""
    if not text or not mapping:
        return text

    clean_items = [
        (k.strip(), v.strip())
        for k, v in mapping.items()
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
    ]
    if not clean_items:
        return text

    # Longest keys first so multi-word entries take precedence over single words.
    clean_items.sort(key=lambda kv: len(kv[0]), reverse=True)
    lookup: dict[str, tuple[str, str]] = {}
    patterns: list[str] = []
    for key, phonetic in clean_items:
        low = key.lower()
        if low not in lookup:
            lookup[low] = (key, phonetic)
            patterns.append(re.escape(key))

    combined = re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)

    def _replace(match: re.Match[str]) -> str:
        matched = match.group(0)
        entry = lookup.get(matched.lower())
        if entry is None:
            return matched
        orig_key, phonetic = entry
        return _adapt_case(matched, orig_key, phonetic)

    return combined.sub(_replace, text)
