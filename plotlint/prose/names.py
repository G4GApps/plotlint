"""Cast name corpus drawer and phonetic/edit-distance collision checker."""

from __future__ import annotations

import csv
import functools
import json
import random
import re
import unicodedata
from pathlib import Path
from typing import Any

from .. import context as ctx

_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ']+")

_SOUNDEX_MAP = {
    **{c: "1" for c in "BFPV"},
    **{c: "2" for c in "CGJKQSXZ"},
    **{c: "3" for c in "DT"},
    "L": "4",
    **{c: "5" for c in "MN"},
    "R": "6",
}


def _ascii_alpha(word: str) -> str:
    norm = unicodedata.normalize("NFKD", word)
    ascii_str = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z]", "", ascii_str).upper()


def levenshtein(a: str, b: str) -> int:
    """Compute pure-Python Levenshtein edit distance between two strings."""
    s1 = _ascii_alpha(a).lower()
    s2 = _ascii_alpha(b).lower()
    if s1 == s2:
        return 0
    if not s1:
        return len(s2)
    if not s2:
        return len(s1)
    if len(s1) < len(s2):
        s1, s2 = s2, s1
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1, 1):
        curr = [i]
        for j, c2 in enumerate(s2, 1):
            ins = curr[j - 1] + 1
            dele = prev[j] + 1
            sub = prev[j - 1] + (0 if c1 == c2 else 1)
            curr.append(min(ins, dele, sub))
        prev = curr
    return prev[-1]


def soundex(word: str) -> str:
    """Compute standard 4-character American Soundex key."""
    clean = _ascii_alpha(word)
    if not clean:
        return ""
    first = clean[0]
    digits: list[str] = []
    prev_code = _SOUNDEX_MAP.get(first, "")
    for ch in clean[1:]:
        if ch in "HW":
            continue
        code = _SOUNDEX_MAP.get(ch, "")
        if code and code != prev_code:
            digits.append(code)
        prev_code = code if code else ""
    return (first + "".join(digits) + "000")[:4]


def metaphone(word: str) -> str:
    """Compute a simplified phonetic Metaphone key for English-market name comparison."""
    w = _ascii_alpha(word)
    if not w:
        return ""
    # Drop silent leading letter pairs.
    for prefix in ("KN", "GN", "PN", "AE", "WR"):
        if w.startswith(prefix):
            w = w[1:]
            break
    if w.startswith("X"):
        w = "S" + w[1:]
    elif w.startswith("WH"):
        w = "W" + w[2:]

    out: list[str] = []
    i = 0
    n = len(w)
    vowels = set("AEIOUY")
    while i < n:
        ch = w[i]
        nxt = w[i + 1] if i + 1 < n else ""
        nxt2 = w[i + 2] if i + 2 < n else ""

        if ch != "C" and ch == nxt:
            i += 1
            continue

        if ch in vowels:
            if i == 0:
                out.append("A" if ch in "AEI" else ch)
            i += 1
        elif ch == "B":
            if not (i == n - 1 and i > 0 and w[i - 1] == "M"):
                out.append("B")
            i += 1
        elif ch == "C":
            if nxt == "H":
                out.append("X")
                i += 2
            elif nxt == "K":
                out.append("K")
                i += 2
            elif nxt in "EIY":
                out.append("S")
                i += 1
            else:
                out.append("K")
                i += 1
        elif ch == "D":
            if nxt == "G" and nxt2 in "EIY":
                out.append("J")
                i += 2
            else:
                out.append("T")
                i += 1
        elif ch == "F":
            out.append("F")
            i += 1
        elif ch == "G":
            if nxt == "H":
                if i + 2 < n and w[i + 2] not in vowels:
                    i += 2
                else:
                    if i == 0:
                        out.append("K")
                    i += 2
            elif nxt == "N" and i + 2 == n:
                i += 2
            elif nxt in "EIY":
                out.append("J")
                i += 1
            else:
                out.append("K")
                i += 1
        elif ch == "H":
            if nxt in vowels and (i == 0 or w[i - 1] not in vowels):
                out.append("H")
            i += 1
        elif ch == "J":
            out.append("J")
            i += 1
        elif ch == "K":
            out.append("K")
            i += 1
        elif ch == "L":
            out.append("L")
            i += 1
        elif ch == "M":
            out.append("M")
            i += 1
        elif ch == "N":
            out.append("N")
            i += 1
        elif ch == "P":
            if nxt == "H":
                out.append("F")
                i += 2
            else:
                out.append("P")
                i += 1
        elif ch == "Q":
            out.append("K")
            i += 1
        elif ch == "R":
            out.append("R")
            i += 1
        elif ch == "S":
            if nxt == "H":
                out.append("X")
                i += 2
            else:
                out.append("S")
                i += 1
        elif ch == "T":
            if nxt == "H":
                out.append("0")
                i += 2
            else:
                out.append("T")
                i += 1
        elif ch == "V":
            out.append("F")
            i += 1
        elif ch in "WY":
            if nxt in vowels:
                out.append(ch)
            i += 1
        elif ch == "X":
            out.append("KS")
            i += 1
        elif ch == "Z":
            out.append("S")
            i += 1
        else:
            i += 1

    # Collapse consecutive identical phonetic symbols.
    deduped: list[str] = []
    for sym in out:
        if not deduped or deduped[-1] != sym:
            deduped.append(sym)
    return "".join(deduped)


@functools.lru_cache(maxsize=1)
def _load_corpus() -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    """Load and deduplicate (first_m, first_f, surnames) from plotlint/data/names/corpus.csv."""
    first_m: dict[str, dict[str, str]] = {}
    first_f: dict[str, dict[str, str]] = {}
    surnames: dict[str, dict[str, str]] = {}

    with ctx.NAMES_CORPUS_PATH.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("name") or "").strip()
            kind = (row.get("kind") or "").strip()
            source = (row.get("source") or "").strip()
            rank_str = (row.get("rank") or "999999").strip()
            try:
                rank = int(rank_str)
            except ValueError:
                rank = 999999

            if not name:
                continue
            entry = {
                "name": name,
                "kind": kind,
                "source": source,
                "rank": str(rank),
            }
            if kind == "first-M":
                if 15 <= rank <= 400 and (name not in first_m or rank < int(first_m[name]["rank"])):
                    first_m[name] = entry
            elif kind == "first-F":
                if 15 <= rank <= 400 and (name not in first_f or rank < int(first_f[name]["rank"])):
                    first_f[name] = entry
            elif kind == "surname":
                if source == "census2010" and 100 <= rank <= 8000:
                    if name not in surnames or rank < int(surnames[name]["rank"]):
                        surnames[name] = entry

    return (
        sorted(first_m.values(), key=lambda r: (int(r["rank"]), r["name"])),
        sorted(first_f.values(), key=lambda r: (int(r["rank"]), r["name"])),
        sorted(surnames.values(), key=lambda r: (int(r["rank"]), r["name"])),
    )


def _load_book_name_context(book_root: str | Path | None) -> tuple[list[str], list[re.Pattern[str]]]:
    """Return (approved_names, banned_name_regexes) for a book."""
    if book_root is None:
        return [], []
    root = ctx.find_book_root(book_root) or Path(book_root)
    approved: list[str] = []
    canon_path = root / "canon.json"
    if canon_path.is_file():
        try:
            canon = json.loads(canon_path.read_text(encoding="utf-8"))
            an = canon.get("approved_names", {})
            if isinstance(an, dict):
                for key in ("cast", "places_brands"):
                    for val in an.get(key, []):
                        if isinstance(val, str) and val.strip():
                            approved.append(val.strip())
        except (OSError, json.JSONDecodeError):
            pass

    banned_pats: list[re.Pattern[str]] = []
    tiers = list(ctx.rule_chain(root))
    book_scrub = root / "scrub-config.json"
    if book_scrub.is_file() and book_scrub not in tiers:
        tiers.append(book_scrub)
    for cfg_path in tiers:
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for entry in cfg.get("banned_names", []):
            pat = entry.get("pattern") if isinstance(entry, dict) else entry
            if isinstance(pat, str) and pat:
                try:
                    banned_pats.append(re.compile(pat, re.IGNORECASE))
                except re.error:
                    continue
    return approved, banned_pats


def _name_tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text) if t]


def _affix_overlap(a: str, b: str) -> bool:
    sa = _ascii_alpha(a).lower()
    sb = _ascii_alpha(b).lower()
    if len(sa) < 4 or len(sb) < 4:
        return False
    if sa[0] != sb[0]:
        return False
    if abs(len(sa) - len(sb)) > 2:
        return False
    return sa[-2:] == sb[-2:] and levenshtein(sa, sb) <= 3


def check_name(candidate: str, *, book_root: str | Path | None = None) -> dict[str, Any]:
    """Check candidate name for phonetic, edit-distance, affix, and banned collisions."""
    approved, banned_pats = _load_book_name_context(book_root)
    cand_clean = candidate.strip()
    cand_tokens = _name_tokens(cand_clean)
    cand_soundex = [soundex(t) for t in cand_tokens]
    cand_metaphone = [metaphone(t) for t in cand_tokens]

    collisions: list[dict[str, Any]] = []
    seen_collisions: set[tuple[str, str, str, str]] = set()

    def add_collision(
        ctype: str,
        target: str,
        ctok: str,
        ttok: str,
        dist: int | None,
        reason: str,
    ) -> None:
        key = (ctype, target, ctok.lower(), ttok.lower())
        if key in seen_collisions:
            return
        seen_collisions.add(key)
        collisions.append({
            "type": ctype,
            "target": target,
            "candidate_token": ctok,
            "target_token": ttok,
            "edit_distance": dist,
            "reason": reason,
        })

    # 1. Check banned_names regexes from rule_chain + scrub-config.
    for pat in banned_pats:
        if pat.search(cand_clean):
            add_collision(
                "banned_name",
                pat.pattern,
                cand_clean,
                pat.pattern,
                None,
                f"matches banned name pattern '{pat.pattern}'",
            )

    # 2. Check against canon.json approved_names (cast + places_brands).
    cand_lower = cand_clean.lower()
    for target in approved:
        if cand_lower == target.lower():
            add_collision(
                "exact_match",
                target,
                cand_clean,
                target,
                0,
                f"exact match with approved name '{target}'",
            )
            continue

        t_tokens = _name_tokens(target)
        for ctok in cand_tokens:
            csdx = soundex(ctok)
            cmph = metaphone(ctok)
            c_len = len(_ascii_alpha(ctok))
            for ttok in t_tokens:
                t_len = len(_ascii_alpha(ttok))
                dist = levenshtein(ctok, ttok)
                if ctok.lower() == ttok.lower():
                    add_collision(
                        "exact_match",
                        target,
                        ctok,
                        ttok,
                        0,
                        f"shares exact token '{ctok}' with '{target}'",
                    )
                    continue

                if c_len >= 3 and t_len >= 3:
                    tsdx = soundex(ttok)
                    tmph = metaphone(ttok)
                    if (csdx and csdx == tsdx) or (cmph and len(cmph) >= 2 and cmph == tmph):
                        add_collision(
                            "phonetic_match",
                            target,
                            ctok,
                            ttok,
                            dist,
                            f"phonetic collision ({ctok} ~ {ttok} in '{target}')",
                        )
                        continue

                max_dist = 1 if min(c_len, t_len) <= 3 else 2
                if min(c_len, t_len) >= 3 and dist <= max_dist:
                    add_collision(
                        "edit_distance",
                        target,
                        ctok,
                        ttok,
                        dist,
                        f"edit distance {dist} between '{ctok}' and '{ttok}' in '{target}'",
                    )
                    continue

                if _affix_overlap(ctok, ttok):
                    add_collision(
                        "affix_overlap",
                        target,
                        ctok,
                        ttok,
                        dist,
                        f"shared initial and ending between '{ctok}' and '{ttok}' in '{target}'",
                    )

    return {
        "candidate": cand_clean,
        "ok": len(collisions) == 0,
        "soundex": cand_soundex,
        "metaphone": cand_metaphone,
        "collisions": collisions,
    }


def draw_names(
    count: int = 6,
    *,
    gender: str | None = None,
    role: str | None = None,
    book_root: str | Path | None = None,
    seed: int | None = None,
) -> list[dict[str, str]]:
    """Draw candidate names from corpus.csv free of collisions against book canon."""
    if count <= 0:
        return []

    first_m, first_f, surnames = _load_corpus()
    rng = random.Random(seed)

    g_norm = (gender or "any").strip().lower()
    if g_norm in {"m", "male", "first-m"}:
        first_pool = list(first_m)
    elif g_norm in {"f", "female", "first-f"}:
        first_pool = list(first_f)
    else:
        first_pool = list(first_m) + list(first_f)

    surname_pool = list(surnames)
    rng.shuffle(first_pool)
    rng.shuffle(surname_pool)

    role_norm = (role or "").strip().lower()
    results: list[dict[str, str]] = []
    seen_names: set[str] = set()

    if role_norm == "first":
        for entry in first_pool:
            cand = entry["name"]
            if cand.lower() in seen_names:
                continue
            if book_root is not None and not check_name(cand, book_root=book_root)["ok"]:
                continue
            seen_names.add(cand.lower())
            results.append({
                "name": cand,
                "first": cand,
                "gender": entry["kind"].split("-")[-1],
                "source": entry["source"],
                "role": "first",
            })
            if len(results) >= count:
                break
        return results

    if role_norm == "surname":
        for entry in surname_pool:
            cand = entry["name"]
            if cand.lower() in seen_names:
                continue
            if book_root is not None and not check_name(cand, book_root=book_root)["ok"]:
                continue
            seen_names.add(cand.lower())
            results.append({
                "name": cand,
                "surname": cand,
                "source": entry["source"],
                "role": "surname",
            })
            if len(results) >= count:
                break
        return results

    # Full-name draw ("First Surname").
    max_attempts = max(count * 40, 200)
    f_idx = 0
    s_idx = 0
    attempts = 0
    while len(results) < count and attempts < max_attempts and first_pool and surname_pool:
        attempts += 1
        f_entry = first_pool[f_idx % len(first_pool)]
        s_entry = surname_pool[s_idx % len(surname_pool)]
        f_idx += 1
        s_idx += 1
        full = f"{f_entry['name']} {s_entry['name']}"
        if full.lower() in seen_names:
            continue
        if book_root is not None and not check_name(full, book_root=book_root)["ok"]:
            continue
        seen_names.add(full.lower())
        results.append({
            "name": full,
            "first": f_entry["name"],
            "surname": s_entry["name"],
            "gender": f_entry["kind"].split("-")[-1],
            "source": f"{f_entry['source']}+{s_entry['source']}",
            "role": role or "cast",
        })

    return results
