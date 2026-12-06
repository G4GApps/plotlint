"""Configurable, style-pack-driven prose craft linter for PlotLint."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import (
    is_structural_line,
    mask_dialogue,
    resolve_prose_files,
    split_paragraphs,
    split_sentences,
    strip_dialogue,
    strip_frontmatter,
)

DEFAULT_STYLE_PACKS = ["universal", "en-us", "plain-spoken"]

_DEFAULT_WATCH_WORDS = [
    "gingerly",
    "warmth",
    "practically",
    "carefully",
    "quietly",
    "suddenly",
    "simply",
    "gleaming",
    "weathered",
    "worn",
]
_DEFAULT_STOP_NGRAM_WORDS = [
    "i", "the", "a", "an", "and", "but", "of", "in", "on",
    "at", "to", "it", "was", "were", "had", "she", "he", "they",
]

_NOUN_ECHO_RE = re.compile(
    r"([^.!?]{4,80}?),\s+and\s+(?:the|that|this|it)\s+(\w{3,})\s+(?:was|were|had|is|are)\b",
    re.IGNORECASE,
)

_Q_CHAR = r'["“”]'
_SAID_TAG = r"(?:(?:[A-Z]\w+|he|she|I|they|we)\s+said\b|said\s+(?:[A-Z]\w+|he|she|I|they|we))"
_QUESTION_TAG_RES = [
    re.compile(_Q_CHAR + r'[^"“”]*\?[^"“”]*' + _Q_CHAR + r"\s*(?:,\s*)?" + _SAID_TAG),
    re.compile(_Q_CHAR + r'[^"“”]*' + _Q_CHAR + r"\s*,?\s*" + _SAID_TAG + r"\s*,\s*" + _Q_CHAR + r'[^"“”]*\?'),
]

_DUP_PHRASE_RE = re.compile(r"\b((?:\w+[ ,]+){2,7}\w+)([, ]+)\1\b", re.IGNORECASE)

_PS_NUMERAL = r"zero|one|two|three|four|five|six|seven|eight|nine|ten"
_BARE_NUMERAL_RE = re.compile(
    rf"\b(?:was|is|been|be|had|gave me|got) an? (?:{_PS_NUMERAL})\b"
    rf"(?!-|\s+(?:o'clock|of|to|in|on|at|hundred|thousand|percent|[a-z]+s?\b))",
    re.IGNORECASE,
)
_REFERENTLESS_ORDINAL_RE = re.compile(r"\bthe (?:first|second|third|fourth|last) one\b", re.IGNORECASE)
_PS_DET = (
    r"(?:the|a|an|his|her|its|their|my|our|your|that|this|these|those|"
    r"each|every|another|other|next|same|both|two|three|four|five)"
)
_PS_NON_NOUN = {
    "one", "ones", "way", "ways", "thing", "things", "first", "second", "third",
    "fourth", "last", "that", "this", "these", "those", "there", "their", "them",
    "they", "then", "than", "what", "when", "where", "which", "while", "with",
    "without", "would", "could", "should", "been", "being", "have", "has", "had",
    "was", "were", "are", "is", "and", "but", "for", "not", "its", "his", "her",
    "him", "she", "you", "your", "our", "from", "into", "onto", "over", "under",
    "about", "after", "before", "because", "again", "against", "own", "very",
    "just", "only", "also", "some", "any", "each", "every", "other", "another",
    "same", "such", "much", "more", "most", "less", "like", "said", "say", "says",
    "did", "does", "doing", "done", "get", "got", "going", "went", "gone", "come",
    "came", "take", "took", "taken", "made", "make", "put", "kept", "keep", "left",
    "right", "back", "down", "still", "never", "ever", "always", "already", "here",
    "how", "why", "who", "whom", "whose",
}

_PERSONIFY_DET = (
    r"the|a|an|that|this|these|those|his|her|its|their|my|our|your|"
    r"every|each|one|another|some|no|both"
)

_SEPARATION_WATCH = [
    (
        re.compile(
            r"\bit\s+(?!(?:whether|so|when|as|what|if|that|though|while|unless|until|because|where|and|or|but|than|like)\b)\w+\s+it\b",
            re.IGNORECASE,
        ),
        "PRONOUN-TWIN",
        "two 'it's sharing one clause — confirm they do not confuse the reader",
    ),
    (
        re.compile(
            r"\b(?!(?:that|this|with|then|from|were|have|they|when|what|would|could|there|their|been|into|over|down|back|about|said|which|because|while|the|and|his|her)\b)(\w{4,})\b[^.\n!?]{0,60}\band then\b[^.\n!?]{0,60}\b\1\b",
            re.IGNORECASE,
        ),
        "VERB-AS-SEQUENCE",
        "same word on both sides of 'and then' — verify the second clause adds new action",
    ),
]

_SPLICE_SUB_HEAD_RE = re.compile(
    r"^(?:if|when|whatever|whenever|because|since|although|though|while|unless|until|"
    r"after|before|as|once|where|wherever|dry|folded|worn|at|from|in|on|with|by|for|to|and|but|then|so)\b",
    re.IGNORECASE,
)
_SPLICE_CORE_RE = re.compile(
    r"([A-Z][^.!?\"\n]{15,90}?),\s+(?:it|he|she|they|we|I|there)\s+"
    r"(?:is|was|were|are|had|has|does|do|did|would|will|can|could|gets?|puts?|takes?|comes?|goes?|knows?|means?|makes?)\b"
)

_TENSE_PRESENT_RE = re.compile(
    r"(?<!\bto\s)(?<!\bwould\s)(?<!\bcould\s)(?<!\bshould\s)(?<!\bmight\s)(?<!\bmust\s)(?<!\bmay\s)(?<!\bwill\s)(?<!\bcan\s)(?<!\bdid\s)(?<!\bnot\s)"
    r"\b(?:is|are|am|has|have|does|do not|don't|doesn't|isn't|aren't|hasn't|haven't)\b"
)
_TENSE_PAST_RE = re.compile(
    r"(?<!\bif\s)(?<!\bas if\s)(?<!\bas though\s)"
    r"\b(?:was|were|wasn't|weren't|hadn't|didn't|said|asked|walked|looked|stood|sat|went|came|took|saw)\b"
)


def _read_json_safe(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _find_primary_config(path: Path, explicit_config: str | Path | None) -> Path | None:
    if explicit_config is not None:
        exp = Path(explicit_config)
        if exp.is_dir():
            exp = exp / "scrub-config.json"
        return exp.resolve() if exp.is_file() else None

    cur = path.resolve()
    start_dir = cur.parent if cur.is_file() or (not cur.exists() and cur.suffix) else cur
    ws = ctx.find_workspace_root(start_dir)
    for cand_dir in (start_dir, *start_dir.parents):
        cfg = cand_dir / "scrub-config.json"
        if cfg.is_file():
            return cfg
        if ws is not None and cand_dir == ws:
            break
    return ctx.series_scrub_config(start_dir)


def _normalize_ruling(entry: Any) -> dict[str, str] | None:
    if isinstance(entry, dict) and "pattern" in entry:
        return {"pattern": str(entry["pattern"]), "note": str(entry.get("note", "style ruling"))}
    if isinstance(entry, str) and entry:
        return {"pattern": entry, "note": "style ruling"}
    return None


def _normalize_patterns(items: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, dict) and "pattern" in item:
            out.append({"pattern": str(item["pattern"]), "note": str(item.get("note", ""))})
        elif isinstance(item, str) and item:
            out.append({"pattern": item, "note": ""})
    return out


def _as_regex_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [v for v in val if isinstance(v, str) and v]
    if isinstance(val, str) and val:
        return [val]
    return []


def resolve_scrub_config(path: str | Path, explicit_config: str | Path | None = None) -> dict[str, Any]:
    """Resolve scrub-config.json, load active style packs, and compose rule_chain tiers."""
    target = Path(path)
    primary_path = _find_primary_config(target, explicit_config)
    primary_cfg = _read_json_safe(primary_path)

    anchor: Path = primary_path if primary_path is not None else target.resolve()
    ws = ctx.find_workspace_root(anchor if anchor.exists() else target)

    if "style_packs" in primary_cfg and isinstance(primary_cfg["style_packs"], list):
        pack_names = [str(p) for p in primary_cfg["style_packs"]]
    else:
        pack_names = list(DEFAULT_STYLE_PACKS)

    packs = [ctx.load_style_pack(name, ws) for name in pack_names]

    kill_list: list[dict[str, str]] = []
    britishisms: list[str] = []
    reveal_cadence: list[str] = []
    emotion_naming: list[str] = []
    unearned_adj: list[str] = []
    self_announce: list[str] = []
    mirror_pair: list[str] = []
    comma_tail: list[str] = []
    adverb_tag: list[str] = []
    ornamental_tags: list[str] = []
    limited_tags: list[str] = []
    limited_tag_max = 2
    sensory_triad: list[str] = []
    generic_triad: list[str] = []
    em_dash_max = 2
    epigram_max_ratio = 0.125
    epigram_words = 7
    ngram_n = 3
    ngram_max = 3
    splice_max_per_10k = 3.0
    run_on_cfg: dict[str, int] = {"words": 75, "ands": 6, "commas": 8}
    watch_words_list: list[str] = list(_DEFAULT_WATCH_WORDS)
    watch_words_default_max = 5
    stop_ngram_words: list[str] = list(_DEFAULT_STOP_NGRAM_WORDS)
    plain_speech_enabled = False
    personify_subjects: list[str] = []
    personify_verbs: list[str] = []
    ruling_watch: list[dict[str, str]] = []
    seen_rulings: set[tuple[str, str]] = set()

    def add_ruling(item: Any) -> None:
        norm = _normalize_ruling(item)
        if norm is None:
            return
        key = (norm["pattern"], norm["note"])
        if key not in seen_rulings:
            seen_rulings.add(key)
            ruling_watch.append(norm)

    for pack in packs:
        kill_list.extend(_normalize_patterns(pack.get("kill_list", [])))
        britishisms.extend(_as_regex_list(pack.get("britishisms")))
        reveal_cadence.extend(_as_regex_list(pack.get("reveal_cadence")))
        emotion_naming.extend(_as_regex_list(pack.get("emotion_naming")))
        unearned_adj.extend(_as_regex_list(pack.get("unearned_adj")))
        self_announce.extend(_as_regex_list(pack.get("self_announce")))
        mirror_pair.extend(_as_regex_list(pack.get("mirror_pair")))
        comma_tail.extend(_as_regex_list(pack.get("comma_tail")))
        adverb_tag.extend(_as_regex_list(pack.get("adverb_tag")))
        ornamental_tags.extend(_as_regex_list(pack.get("ornamental_tags")))
        if isinstance(pack.get("limited_tags"), list):
            limited_tags = [str(t) for t in pack["limited_tags"]]
        if "limited_tag_max" in pack:
            limited_tag_max = int(pack["limited_tag_max"])
        sensory_triad.extend(_as_regex_list(pack.get("sensory_triad")))
        generic_triad.extend(_as_regex_list(pack.get("generic_triad")))
        if "em_dash_max_per_chapter" in pack:
            em_dash_max = int(pack["em_dash_max_per_chapter"])
        if "epigram_max_ratio" in pack:
            epigram_max_ratio = float(pack["epigram_max_ratio"])
        if "epigram_words" in pack:
            epigram_words = int(pack["epigram_words"])
        if "ngram_n" in pack:
            ngram_n = int(pack["ngram_n"])
        if "ngram_max" in pack:
            ngram_max = int(pack["ngram_max"])
        if "splice_max_per_10k" in pack:
            splice_max_per_10k = float(pack["splice_max_per_10k"])
        if isinstance(pack.get("run_on"), dict):
            ro = pack["run_on"]
            run_on_cfg["words"] = int(ro.get("words", ro.get("max_words", run_on_cfg["words"])))
            run_on_cfg["ands"] = int(ro.get("ands", ro.get("max_ands", run_on_cfg["ands"])))
            run_on_cfg["commas"] = int(ro.get("commas", ro.get("max_commas", run_on_cfg["commas"])))
        if isinstance(pack.get("watch_words"), list):
            watch_words_list = [str(w) for w in pack["watch_words"]]
        if "watch_words_default_max" in pack:
            watch_words_default_max = int(pack["watch_words_default_max"])
        if isinstance(pack.get("stop_ngram_words"), list):
            stop_ngram_words = [str(w).lower() for w in pack["stop_ngram_words"]]
        if pack.get("plain_speech"):
            plain_speech_enabled = True
        pw = pack.get("personify_watch")
        if isinstance(pw, dict):
            personify_subjects.extend(str(s) for s in pw.get("subjects", []))
            personify_verbs.extend(str(v) for v in pw.get("verbs", []))
        for rw in pack.get("ruling_watch", []):
            add_ruling(rw)

    # Compose upper tiers (universe -> series) then primary scrub-config.
    chain_paths: list[Path] = []
    if anchor.exists():
        chain_paths.extend(ctx.rule_chain(anchor))
    elif target.exists():
        chain_paths.extend(ctx.rule_chain(target))
    if primary_path is not None and primary_path not in chain_paths:
        chain_paths.append(primary_path)

    banned_names: list[str] = []
    for tier_path in chain_paths:
        tier_cfg = _read_json_safe(tier_path)
        for entry in tier_cfg.get("banned_names", []):
            pat = entry.get("pattern") if isinstance(entry, dict) else entry
            if isinstance(pat, str) and pat and pat not in banned_names:
                banned_names.append(pat)
        for rw in tier_cfg.get("ruling_watch", []):
            add_ruling(rw)

    # Book-level overrides and whitelists.
    if isinstance(primary_cfg.get("run_on"), dict):
        ro = primary_cfg["run_on"]
        run_on_cfg["words"] = int(ro.get("words", ro.get("max_words", run_on_cfg["words"])))
        run_on_cfg["ands"] = int(ro.get("ands", ro.get("max_ands", run_on_cfg["ands"])))
        run_on_cfg["commas"] = int(ro.get("commas", ro.get("max_commas", run_on_cfg["commas"])))

    ww_cfg = primary_cfg.get("watch_words")
    watch_word_overrides: dict[str, int] = {}
    if isinstance(ww_cfg, dict):
        watch_words_default_max = int(ww_cfg.get("default_max", watch_words_default_max))
        if isinstance(ww_cfg.get("words"), list):
            watch_words_list = [str(w) for w in ww_cfg["words"]]
        if isinstance(ww_cfg.get("overrides"), dict):
            watch_word_overrides = {str(k).lower(): int(v) for k, v in ww_cfg["overrides"].items()}
    elif isinstance(ww_cfg, list):
        watch_words_list = [str(w) for w in ww_cfg]

    pw_extra = primary_cfg.get("personify_watch_extra") or {}
    if isinstance(pw_extra, dict):
        personify_subjects.extend(str(s) for s in pw_extra.get("subjects", []))
        personify_verbs.extend(str(v) for v in pw_extra.get("verbs", []))

    return {
        "config_path": str(primary_path) if primary_path else None,
        "rule_chain": [str(p) for p in chain_paths],
        "style_packs": pack_names,
        "kill_list": kill_list,
        "britishisms": britishisms,
        "reveal_cadence": reveal_cadence,
        "emotion_naming": emotion_naming,
        "unearned_adj": unearned_adj,
        "self_announce": self_announce,
        "mirror_pair": mirror_pair,
        "comma_tail": comma_tail,
        "adverb_tag": adverb_tag,
        "ornamental_tags": ornamental_tags,
        "limited_tags": limited_tags,
        "limited_tag_max": limited_tag_max,
        "sensory_triad": sensory_triad,
        "generic_triad": generic_triad,
        "em_dash_max_per_chapter": int(primary_cfg.get("em_dash_max_per_chapter", em_dash_max)),
        "epigram_max_ratio": float(primary_cfg.get("epigram_max_ratio", epigram_max_ratio)),
        "epigram_words": int(primary_cfg.get("epigram_words", epigram_words)),
        "ngram_n": int(primary_cfg.get("ngram_n", ngram_n)),
        "ngram_max": int(primary_cfg.get("ngram_max", ngram_max)),
        "splice_max_per_10k": float(primary_cfg.get("splice_max_per_10k", splice_max_per_10k)),
        "splice_gate": bool(primary_cfg.get("splice_gate", False)),
        "run_on": run_on_cfg,
        "watch_words": {
            "words": watch_words_list,
            "default_max": watch_words_default_max,
            "overrides": watch_word_overrides,
        },
        "stop_ngram_words": stop_ngram_words,
        "stop_ngram_names": [str(n).lower() for n in primary_cfg.get("stop_ngram_names", [])],
        "banned_names": banned_names,
        "ruling_watch": ruling_watch,
        "plain_speech": plain_speech_enabled,
        "elliptical_banned": _normalize_patterns(primary_cfg.get("elliptical_banned", [])),
        "personify_watch": {
            "subjects": list(dict.fromkeys(personify_subjects)),
            "verbs": list(dict.fromkeys(personify_verbs)),
        },
        "approved_literals": list(primary_cfg.get("approved_literals", [])),
        "epigram_ok": _extract_string_list(primary_cfg.get("epigram_ok", []), "line"),
        "pet_phrase_ok": set(s.lower() for s in _extract_string_list(primary_cfg.get("pet_phrase_ok", []), "gram")),
        "plain_speech_ok": _extract_string_list(primary_cfg.get("plain_speech_ok", []), "pattern"),
        "personify_watch_ok": _extract_string_list(primary_cfg.get("personify_watch_ok", []), "pattern"),
        "question_tag_ok": _extract_string_list(primary_cfg.get("question_tag_ok", []), "pattern"),
        "run_on_ok": _extract_string_list(primary_cfg.get("run_on_ok", []), "pattern"),
        "dup_phrase_ok": _extract_string_list(primary_cfg.get("dup_phrase_ok", []), "pattern"),
        "splice_ok": _extract_string_list(primary_cfg.get("splice_ok", []), "pattern"),
    }


def _extract_string_list(items: Any, dict_key: str) -> list[str]:
    out: list[str] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str) and item:
            out.append(item)
        elif isinstance(item, dict) and item.get(dict_key):
            out.append(str(item[dict_key]))
    return out


def _matches_any(patterns: list[str], text: str) -> bool:
    for pat in patterns:
        try:
            if re.search(pat, text, re.IGNORECASE):
                return True
        except re.error:
            if pat.lower() in text.lower():
                return True
    return False


def _is_approved_literal(match_text: str, line_text: str, config: dict[str, Any]) -> bool:
    for entry in config.get("approved_literals", []):
        if isinstance(entry, str) and entry:
            try:
                if re.search(entry, line_text, re.IGNORECASE):
                    return True
            except re.error:
                if entry.lower() in line_text.lower():
                    return True
        elif isinstance(entry, dict):
            watch = entry.get("watch")
            ctx_pat = entry.get("context")
            pat = entry.get("pattern")
            try:
                if watch and ctx_pat:
                    if re.search(watch, match_text, re.IGNORECASE) and re.search(ctx_pat, line_text, re.IGNORECASE):
                        return True
                elif pat:
                    if re.search(pat, line_text, re.IGNORECASE):
                        return True
                elif ctx_pat:
                    if re.search(ctx_pat, line_text, re.IGNORECASE):
                        return True
            except re.error:
                continue
    return False


def _make_item(rule: str, line: int, fragment: str, note: str, path_label: str) -> dict[str, Any]:
    return {
        "rule": rule,
        "line": line,
        "fragment": fragment,
        "note": note,
        "path": path_label,
    }


def _scan_line_patterns(
    lines: list[str],
    patterns: list[str] | list[dict[str, str]],
    rule: str,
    config: dict[str, Any],
    path_label: str,
    line_offset: int,
    default_note: str = "",
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for entry in patterns:
        if isinstance(entry, dict):
            pat = entry.get("pattern", "")
            note = entry.get("note", default_note)
        else:
            pat = entry
            note = default_note
        if not pat:
            continue
        try:
            compiled = re.compile(pat, re.IGNORECASE)
        except re.error:
            continue
        for idx, line in enumerate(lines, 1):
            for m in compiled.finditer(line):
                frag = m.group(0).strip()
                if _is_approved_literal(frag, line, config):
                    continue
                hits.append(_make_item(rule, idx + line_offset, frag[:80], note, path_label))
    return hits


def _scan_noun_echo(lines: list[str], config: dict[str, Any], path_label: str, line_offset: int) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, 1):
        for m in _NOUN_ECHO_RE.finditer(line):
            clause, w2 = m.group(1).lower(), m.group(2).lower()
            for w1 in re.findall(r"[a-z']+", clause):
                stem = min(len(w1), len(w2))
                if stem >= 4 and w1[:stem] == w2[:stem] and w1 != "and":
                    frag = m.group(0)[-80:]
                    if not _is_approved_literal(frag, line, config):
                        hits.append(_make_item(
                            "NOUN-ECHO",
                            idx + line_offset,
                            frag,
                            "repeated noun echo across coordinated clauses",
                            path_label,
                        ))
                    break
    return hits


def _ps_referents(window: str) -> list[str]:
    found: list[str] = []
    for m in re.finditer(rf"\b{_PS_DET}\s+(?:[a-z]+\s+){{0,2}}([a-z]{{3,}})\b", window, re.IGNORECASE):
        w = m.group(1).lower()
        if w not in _PS_NON_NOUN:
            found.append(w)
    for m in re.finditer(r"\b([a-z]{4,}s)\b", window, re.IGNORECASE):
        w = m.group(1).lower()
        if w not in _PS_NON_NOUN and not w.endswith("ss"):
            found.append(w)
    return found


def _ps_repeated_nouns(para: str) -> list[str]:
    counts = Counter(w.lower() for w in re.findall(r"[A-Za-z']{4,}", para))
    return [w for w, n in counts.items() if n >= 2 and w not in _PS_NON_NOUN]


def _scan_plain_speech(
    text: str,
    config: dict[str, Any],
    path_label: str,
    line_offset: int,
) -> list[dict[str, Any]]:
    elliptical = config.get("elliptical_banned", [])
    if not config.get("plain_speech") and not elliptical:
        return []

    ps_ok = config.get("plain_speech_ok", [])
    hits: list[dict[str, Any]] = []

    for start, block in split_paragraphs(text):
        if block.lstrip().startswith("#"):
            continue
        block_lines = block.split("\n")

        def line_of(offset: int) -> int:
            return start + block[:offset].count("\n") + line_offset

        def line_text(offset: int) -> str:
            return block_lines[block[:offset].count("\n")]

        narration = mask_dialogue(block)

        if config.get("plain_speech"):
            for m in _BARE_NUMERAL_RE.finditer(narration):
                lt = line_text(m.start())
                frag = m.group(0).strip()
                if _matches_any(ps_ok, lt) or _is_approved_literal(frag, lt, config):
                    continue
                hits.append(_make_item(
                    "PLAIN-SPEECH",
                    line_of(m.start()),
                    frag,
                    "BARE-NUMERAL: numeral standing in for an unnamed counted noun",
                    path_label,
                ))

            stripped_para = _REFERENTLESS_ORDINAL_RE.sub(" ", narration)
            repeated = _ps_repeated_nouns(stripped_para)
            sents = split_sentences(narration)
            for m in _REFERENTLESS_ORDINAL_RE.finditer(narration):
                if repeated:
                    continue
                phrase = m.group(0).lower()
                idx = next((k for k, s in enumerate(sents) if phrase in s.lower()), 0)
                window = _REFERENTLESS_ORDINAL_RE.sub(" ", " ".join(sents[max(0, idx - 1): idx + 1]))
                if _ps_referents(window):
                    continue
                lt = line_text(m.start())
                if _matches_any(ps_ok, lt) or _is_approved_literal(m.group(0), lt, config):
                    continue
                hits.append(_make_item(
                    "PLAIN-SPEECH",
                    line_of(m.start()),
                    m.group(0),
                    "REFERENTLESS-ORDINAL: ordinal 'one' lacks a referent noun in paragraph",
                    path_label,
                ))

        for entry in elliptical:
            pat = entry.get("pattern", "")
            note = entry.get("note", "elliptical construction")
            if not pat:
                continue
            try:
                compiled = re.compile(pat, re.IGNORECASE)
            except re.error:
                continue
            for m in compiled.finditer(block):
                lt = line_text(m.start())
                frag = m.group(0).strip()
                if _matches_any(ps_ok, lt) or _is_approved_literal(frag, lt, config):
                    continue
                hits.append(_make_item("PLAIN-SPEECH", line_of(m.start()), frag, note, path_label))

    return hits


def _scan_tense(lines: list[str], tense: str, path_label: str, line_offset: int) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    mode = tense.lower().strip()
    if mode not in {"past", "present"}:
        return hits
    pat = _TENSE_PRESENT_RE if mode == "past" else _TENSE_PAST_RE
    note = (
        "present-tense verb in past-tense narration"
        if mode == "past"
        else "past-tense verb in present-tense narration"
    )
    for idx, line in enumerate(lines, 1):
        if is_structural_line(line):
            continue
        narration = strip_dialogue(line)
        for sent in split_sentences(narration):
            if len(sent.split()) <= 3:
                continue
            m = pat.search(sent)
            if m:
                hits.append(_make_item("TENSE", idx + line_offset, sent[:80], f"{note} ('{m.group(0)}')", path_label))
                break
    return hits


def _scan_personify(text: str, config: dict[str, Any], path_label: str, line_offset: int) -> list[dict[str, Any]]:
    pw = config.get("personify_watch") or {}
    subjects = pw.get("subjects") or []
    verbs = pw.get("verbs") or []
    if not subjects or not verbs:
        return []

    sub_alt = "|".join(re.escape(s) for s in subjects)
    verb_alt = "|".join(re.escape(v).replace(r"\ ", r"\s+") for v in verbs)
    pat = re.compile(
        rf"(?:\b(?P<det>{_PERSONIFY_DET})\s+)?"
        rf"\b(?P<subj>{sub_alt})(?:e?s)?\b"
        rf"(?:\s+[\w'’-]+){{0,2}}\s+"
        rf"\b(?P<verb>{verb_alt})\b",
        re.IGNORECASE,
    )
    ok_pats = config.get("personify_watch_ok", [])
    reports: list[dict[str, Any]] = []
    for start, block in split_paragraphs(text):
        if block.lstrip().startswith("#"):
            continue
        block_lines = block.split("\n")
        narration = mask_dialogue(block)
        for m in pat.finditer(narration):
            if m.group("det") is None:
                before = narration[:m.start()].rstrip()
                if before and before[-1] not in ".!?;:—-“\"":
                    continue
            nl = block[:m.start()].count("\n")
            line_text = block_lines[nl]
            if _matches_any(ok_pats, line_text):
                continue
            frag = re.sub(r"\s+", " ", m.group(0).strip())
            reports.append(_make_item(
                "PERSONIFY-WATCH",
                start + nl + line_offset,
                frag,
                f"inanimate '{m.group('subj').lower()}' with agentive verb '{m.group('verb').lower()}'",
                path_label,
            ))
    return reports


def _scan_advisories(
    text: str,
    lines: list[str],
    config: dict[str, Any],
    path_label: str,
    line_offset: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Return (advisory_reports, extra_hits_from_splice_gate, splice_count)."""
    reports: list[dict[str, Any]] = []
    extra_hits: list[dict[str, Any]] = []

    reports.extend(_scan_personify(text, config, path_label, line_offset))

    for idx, line in enumerate(lines, 1):
        for pat, kind, note in _SEPARATION_WATCH:
            for m in pat.finditer(line):
                frag = line[max(0, m.start() - 20): m.end() + 20].strip()
                reports.append(_make_item(
                    "SEPARATION-WATCH",
                    idx + line_offset,
                    f"{kind}: {frag}",
                    note,
                    path_label,
                ))

    for gpat in config.get("generic_triad", []):
        reports.extend(_scan_line_patterns(lines, [gpat], "GENERIC-TRIAD", config, path_label, line_offset, "generic three-item triad"))

    ro = config.get("run_on", {})
    max_words = int(ro.get("words", 75))
    max_ands = int(ro.get("ands", 6))
    max_commas = int(ro.get("commas", 8))
    run_on_ok = config.get("run_on_ok", [])

    for idx, line in enumerate(lines, 1):
        if is_structural_line(line) or _matches_any(run_on_ok, line):
            continue
        for sent in split_sentences(line):
            w = len(sent.split())
            na = len(re.findall(r"\band\b", sent, re.IGNORECASE))
            nc = sent.count(",")
            broke: list[str] = []
            if w >= 25 and w > max_words:
                broke.append(f"{w}w>{max_words}")
            if na > max_ands:
                broke.append(f"{na} ands>{max_ands}")
            if w >= 25 and nc > max_commas:
                broke.append(f"{nc} commas>{max_commas}")
            if broke:
                reports.append(_make_item(
                    "RUN-ON",
                    idx + line_offset,
                    sent[:80],
                    ", ".join(broke),
                    path_label,
                ))

    splice_ok = config.get("splice_ok", [])
    splice_gate = bool(config.get("splice_gate", False))
    splice_count = 0
    for idx, line in enumerate(lines, 1):
        if is_structural_line(line):
            continue
        for m in _SPLICE_CORE_RE.finditer(line):
            if _SPLICE_SUB_HEAD_RE.match(m.group(1).strip()):
                continue
            ctx_frag = line[max(0, m.start() - 20): m.end() + 20].strip()
            if _matches_any(splice_ok, ctx_frag):
                continue
            splice_count += 1
            item = _make_item(
                "COMMA-SPLICE",
                idx + line_offset,
                ctx_frag[:80],
                "independent clauses joined by comma",
                path_label,
            )
            if splice_gate:
                extra_hits.append(item)
            else:
                reports.append(item)

    return reports, extra_hits, splice_count


def scrub_text(
    text: str,
    config: dict[str, Any],
    *,
    tense: str | None = None,
    path_label: str = "input",
    strip_yaml: bool = False,
    line_offset: int = 0,
) -> dict[str, Any]:
    """Run all style-pack and law-chain prose checks against a single text."""
    working = text
    offset = line_offset
    if strip_yaml:
        working, yaml_offset = strip_frontmatter(text)
        offset += yaml_offset

    lines = working.splitlines()
    hits: list[dict[str, Any]] = []

    hits.extend(_scan_line_patterns(lines, config.get("kill_list", []), "KILL-LIST", config, path_label, offset, "kill-list phrase"))
    hits.extend(_scan_line_patterns(lines, config.get("reveal_cadence", []), "REVEAL-CADENCE", config, path_label, offset, "reveal-cadence construction"))
    hits.extend(_scan_line_patterns(lines, config.get("emotion_naming", []), "EMOTION-NAMING", config, path_label, offset, "explicit emotion naming"))
    hits.extend(_scan_line_patterns(lines, config.get("britishisms", []), "BRITISHISM", config, path_label, offset, "UK phrasing in en-us prose"))
    hits.extend(_scan_line_patterns(lines, config.get("unearned_adj", []), "UNEARNED-ADJ", config, path_label, offset, "unearned evaluative adjective"))
    hits.extend(_scan_line_patterns(lines, config.get("self_announce", []), "SELF-ANNOUNCE", config, path_label, offset, "self-announcing foreshadowing"))
    hits.extend(_scan_line_patterns(lines, config.get("mirror_pair", []), "MIRROR-PAIR", config, path_label, offset, "mirrored epigram pair"))
    hits.extend(_scan_line_patterns(lines, config.get("comma_tail", []), "COMMA-TAIL", config, path_label, offset, "comma-tail asserting appositive"))
    hits.extend(_scan_noun_echo(lines, config, path_label, offset))
    hits.extend(_scan_line_patterns(lines, config.get("adverb_tag", []), "ADVERB-TAG", config, path_label, offset, "adverbial dialogue tag"))
    hits.extend(_scan_line_patterns(lines, config.get("ornamental_tags", []), "ORNAMENTAL-TAG", config, path_label, offset, "ornamental dialogue tag"))
    hits.extend(_scan_line_patterns(lines, config.get("sensory_triad", []), "SENSORY-TRIAD", config, path_label, offset, "formulaic sensory triad"))
    hits.extend(_scan_line_patterns(lines, config.get("ruling_watch", []), "STYLE-RULING", config, path_label, offset, "style ruling watch"))
    hits.extend(_scan_line_patterns(lines, config.get("banned_names", []), "CANON-NAME", config, path_label, offset, "banned canon name"))
    hits.extend(_scan_plain_speech(working, config, path_label, offset))

    limited_max = int(config.get("limited_tag_max", 2))
    for tag in config.get("limited_tags", []):
        count = len(re.findall(rf"\b{re.escape(tag)}\b", working, re.IGNORECASE))
        if count > limited_max:
            hits.append(_make_item("LIMITED-TAG", 0, f"'{tag}' x{count}", f"exceeds max {limited_max} per scene", path_label))

    q_ok = config.get("question_tag_ok", [])
    for pat in _QUESTION_TAG_RES:
        for idx, line in enumerate(lines, 1):
            for m in pat.finditer(line):
                frag = m.group(0).strip()
                if _matches_any(q_ok, frag) or _is_approved_literal(frag, line, config):
                    continue
                hits.append(_make_item(
                    "QUESTION-TAG",
                    idx + offset,
                    frag[:80],
                    "question attributed with 'said' instead of 'asked'",
                    path_label,
                ))

    dup_ok = config.get("dup_phrase_ok", [])
    for idx, line in enumerate(lines, 1):
        for m in _DUP_PHRASE_RE.finditer(line):
            frag = m.group(0).strip()
            if _matches_any(dup_ok, frag) or _is_approved_literal(frag, line, config):
                continue
            hits.append(_make_item("DUP-PHRASE", idx + offset, frag[:80], "immediate 3+ word repetition", path_label))

    em_dash_max = int(config.get("em_dash_max_per_chapter", 2))
    dash_count = working.count("—") + len(re.findall(r"(?<!-)--(?!-)", working))
    if dash_count > em_dash_max:
        hits.append(_make_item("EM-DASH", 0, f"{dash_count} em dashes", f"exceeds max {em_dash_max} per scene", path_label))

    paras = [p for _, p in split_paragraphs(working) if not p.lstrip().startswith("#") and not is_structural_line(p)]
    epigram_words = int(config.get("epigram_words", 7))
    epigram_max_ratio = float(config.get("epigram_max_ratio", 0.125))
    epigram_ok = set(config.get("epigram_ok", []))
    epigrams = 0
    for p in paras:
        sents = split_sentences(p)
        if (
            len(sents) > 1
            and len(sents[-1].split()) < epigram_words
            and not re.search(r'[”"]\s*$', sents[-1])
            and sents[-1].strip() not in epigram_ok
        ):
            epigrams += 1
    epigram_ratio = (epigrams / len(paras)) if paras else 0.0
    if paras and epigrams >= 2 and epigram_ratio > epigram_max_ratio:
        hits.append(_make_item(
            "EPIGRAM",
            0,
            f"{epigrams}/{len(paras)} paragraphs",
            f"short-beat ending ratio {epigram_ratio:.2f} exceeds {epigram_max_ratio:.3f}",
            path_label,
        ))

    if tense is not None:
        hits.extend(_scan_tense(lines, tense, path_label, offset))

    reports, splice_hits, splice_count = _scan_advisories(working, lines, config, path_label, offset)
    hits.extend(splice_hits)

    words_all = re.findall(r"[a-z']+", working.lower())
    narration_words = re.findall(r"[a-z']+", strip_dialogue(working).lower())
    sents_all = split_sentences(working)

    return {
        "ok": len(hits) == 0,
        "hits": hits,
        "reports": reports,
        "stats": {
            "path": path_label,
            "words": len(words_all),
            "narration_words": len(narration_words),
            "sentences": len(sents_all),
            "paragraphs": len(paras),
            "em_dashes": dash_count,
            "epigrams": epigrams,
            "epigram_ratio": round(epigram_ratio, 4),
            "comma_splices": splice_count,
            "hits_count": len(hits),
            "reports_count": len(reports),
        },
    }


def scrub_book(
    book_root: str | Path,
    folder: str = "working-copy",
    *,
    strip_yaml: bool = False,
    tense: str | None = None,
) -> dict[str, Any]:
    """Run scrub_text across all scenes in a book plus book-level frequency checks."""
    files, resolved_root = resolve_prose_files(book_root, folder=folder)
    root = resolved_root or Path(book_root)
    config_anchor = root if (root / "scrub-config.json").is_file() else (files[0] if files else root)
    config = resolve_scrub_config(config_anchor)

    file_results: list[dict[str, Any]] = []
    all_hits: list[dict[str, Any]] = []
    all_reports: list[dict[str, Any]] = []
    narration_texts: list[str] = []
    total_words = 0
    total_splices = 0
    total_epigrams = 0
    total_paragraphs = 0

    for path in files:
        raw = path.read_text(encoding="utf-8")
        body, offset = strip_frontmatter(raw) if strip_yaml else (raw, 0)
        res = scrub_text(body, config, tense=tense, path_label=path.name, line_offset=offset)
        file_results.append({"path": str(path), **res})
        all_hits.extend(res["hits"])
        all_reports.extend(res["reports"])
        narration_texts.append(strip_dialogue(body))
        total_words += res["stats"]["words"]
        total_splices += res["stats"]["comma_splices"]
        total_epigrams += res["stats"]["epigrams"]
        total_paragraphs += res["stats"]["paragraphs"]

    book_hits: list[dict[str, Any]] = []
    joined_narration = "\n".join(narration_texts).lower()
    narration_tokens = re.findall(r"[a-z']+", joined_narration)
    token_counts = Counter(narration_tokens)

    # PET-PHRASE: repeated N-grams in narration exceeding ngram_max.
    ngram_n = int(config.get("ngram_n", 3))
    ngram_max = int(config.get("ngram_max", 3))
    stop_set = set(config.get("stop_ngram_words", [])) | set(config.get("stop_ngram_names", []))
    pet_ok = set(config.get("pet_phrase_ok", set()))
    ngrams = Counter(" ".join(narration_tokens[i: i + ngram_n]) for i in range(len(narration_tokens) - ngram_n + 1))
    for gram, count in ngrams.most_common(200):
        if count <= ngram_max or gram in pet_ok:
            continue
        toks = gram.split()
        if toks[0] in stop_set:
            continue
        if all(len(t) > 2 for t in toks):
            book_hits.append(_make_item(
                "PET-PHRASE",
                0,
                f'"{gram}" x{count}',
                f"repeated {ngram_n}-gram exceeds max {ngram_max}/book",
                "BOOK",
            ))

    # WATCH-WORDS: book-wide watch-word frequency caps.
    ww_cfg = config.get("watch_words", {})
    ww_default = int(ww_cfg.get("default_max", 5))
    ww_overrides = ww_cfg.get("overrides", {})
    for word in ww_cfg.get("words", []):
        w_low = word.lower()
        cap = int(ww_overrides.get(w_low, ww_default))
        if token_counts[w_low] > cap:
            book_hits.append(_make_item(
                "WATCH-WORDS",
                0,
                f"'{word}' x{token_counts[w_low]}",
                f"exceeds watch-word cap {cap}/book",
                "BOOK",
            ))

    # SPLICE-DENSITY across book word count.
    splice_cap = float(config.get("splice_max_per_10k", 3.0))
    if total_words > 0 and (total_words > 5000 or total_splices >= 3):
        rate = total_splices / total_words * 10000.0
        if rate > splice_cap:
            book_hits.append(_make_item(
                "SPLICE-DENSITY",
                0,
                f"{total_splices} splices ({rate:.1f}/10k words)",
                f"exceeds cap {splice_cap:.1f}/10k words",
                "BOOK",
            ))

    # Book-wide EPIGRAM density across all paragraphs.
    epigram_max_ratio = float(config.get("epigram_max_ratio", 0.125))
    if total_paragraphs >= 8 and total_epigrams >= 2:
        book_epigram_ratio = total_epigrams / total_paragraphs
        if book_epigram_ratio > epigram_max_ratio:
            book_hits.append(_make_item(
                "EPIGRAM",
                0,
                f"{total_epigrams}/{total_paragraphs} paragraphs",
                f"book short-beat ending ratio {book_epigram_ratio:.2f} exceeds {epigram_max_ratio:.3f}",
                "BOOK",
            ))

    combined_hits = all_hits + book_hits
    return {
        "ok": len(combined_hits) == 0,
        "book_root": str(root),
        "folder": folder,
        "config": config,
        "files": file_results,
        "hits": combined_hits,
        "book_hits": book_hits,
        "reports": all_reports,
        "stats": {
            "files": len(file_results),
            "words": total_words,
            "hits_count": len(combined_hits),
            "reports_count": len(all_reports),
        },
    }


def format_scrub_report(report: dict[str, Any]) -> str:
    """Format a scrub_text or scrub_book result into a concise readable report."""
    lines: list[str] = []
    status = "PASS" if report.get("ok") else "FAIL"
    stats = report.get("stats", {})
    if "files" in report:
        lines.append(
            f"=== scrub_book ({status}): {stats.get('files', 0)} file(s), "
            f"{stats.get('words', 0)} words, {stats.get('hits_count', 0)} hit(s), "
            f"{stats.get('reports_count', 0)} advisory ==="
        )
    else:
        lines.append(
            f"=== scrub_text ({status}): {stats.get('path', 'input')} — "
            f"{stats.get('words', 0)} words, {stats.get('hits_count', 0)} hit(s), "
            f"{stats.get('reports_count', 0)} advisory ==="
        )

    hits = report.get("hits", [])
    if hits:
        lines.append("")
        lines.append("Hard Hits:")
        for h in hits:
            loc = f"L{h['line']}" if h.get("line") else "file"
            lines.append(f"  [{h['rule']}] {h.get('path', '')} {loc}: {h.get('fragment', '')} — {h.get('note', '')}")

    advisories = report.get("reports", [])
    if advisories:
        lines.append("")
        lines.append("Advisory Reports:")
        for r in advisories:
            loc = f"L{r['line']}" if r.get("line") else "file"
            lines.append(f"  [{r['rule']}] {r.get('path', '')} {loc}: {r.get('fragment', '')} — {r.get('note', '')}")

    return "\n".join(lines)
