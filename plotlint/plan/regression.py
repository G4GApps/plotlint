"""Scene-first structural regression gate against canon.json and story-plan.json."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import issue, scene_index_map, scene_markdown_map

COMMON_CAPITALIZED_WORDS = {
    # Pronouns / titles / calendar / numbers
    "I", "Day", "Mr", "Mrs", "Ms", "Dr", "St", "AM", "PM",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
    "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
    "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
    "Eighteen", "Nineteen", "Twenty", "Thirty", "Forty", "Fifty", "Sixty",
    "Seventy", "Eighty", "Ninety", "Hundred", "Thousand",
    "First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth",
}

SPEAKER_RE = re.compile(
    r"\b([A-Z][a-z]{2,})\s+(?:said|asked|replied|whispered|called|answered)\b"
    r"|\b(?:said|asked|replied|whispered|called|answered)\s+([A-Z][a-z]{2,})\b"
)
QUOTED_SPAN_RE = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')


def _approved_name_tokens(canon: dict[str, Any], plan: dict[str, Any]) -> set[str]:
    approved: set[str] = set()
    an = canon.get("approved_names") or {}
    for bucket in ("cast", "places_brands", "whitelist"):
        for entry in an.get(bucket) or []:
            if not isinstance(entry, str):
                continue
            approved.add(entry)
            for part in re.findall(r"[A-Za-z][A-Za-z'-]+", entry):
                approved.add(part)
    for char_name, toks in (canon.get("character_tokens") or {}).items():
        if isinstance(char_name, str):
            for part in re.findall(r"[A-Za-z][A-Za-z'-]+", char_name):
                approved.add(part)
        if isinstance(toks, list):
            for tok in toks:
                if isinstance(tok, str):
                    approved.add(tok)
    for sc in plan.get("scenes") or []:
        if isinstance(sc, dict):
            for field in ("avatars", "mentioned_only"):
                for name in sc.get(field) or []:
                    for part in re.findall(r"[A-Za-z][A-Za-z'-]+", str(name)):
                        approved.add(part)
    return approved


def _token_to_characters(canon: dict[str, Any]) -> dict[str, set[str]]:
    tok2chars: dict[str, set[str]] = {}
    for char_name, toks in (canon.get("character_tokens") or {}).items():
        if not isinstance(char_name, str) or not isinstance(toks, list):
            continue
        for tok in toks:
            if isinstance(tok, str) and tok:
                tok2chars.setdefault(tok, set()).add(char_name)
    return tok2chars


def _mid_sentence_proper_nouns(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for match in re.finditer(r"\b([A-Z][a-z]{2,})\b", text):
        word = match.group(1)
        start = match.start()
        prefix = text[max(0, start - 2) : start]
        if prefix.strip() in {"", ".", "!", "?", "\u201c", '"', "*", "\u2014", ":"}:
            if not re.search(r"(?:Mrs|Mr|Ms|Dr|St)\.\s$", text[max(0, start - 6) : start]):
                continue
        if word in COMMON_CAPITALIZED_WORDS:
            continue
        counts[word] += 1
    return counts


def _contains_term(text: str, term: str) -> bool:
    if not term:
        return False
    return bool(re.search(re.escape(term), text, re.IGNORECASE))


def run_regression(
    book_root: str | Path,
    folder: str = "working-copy",
    scene_id: str | None = None,
) -> dict[str, Any]:
    """Run scene-first structural regression checks against canon.json and story-plan.json."""
    context = ctx.load_context(book_root)
    book_dir = context["book_dir"]
    plan = context["plan"]
    canon = context["canon"]
    pack = context["pack"]

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    scenes = [s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id")]
    s_idx = scene_index_map(plan)
    if scene_id is not None and scene_id not in s_idx:
        errors.append(issue("PLAN", scene_id, f"scene '{scene_id}' not found in story-plan.json"))
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "stats": {"scenes_checked": 0, "scenes_total": len(scenes), "folder": folder},
        }

    md_map = scene_markdown_map(book_dir, folder=folder)
    approved_tokens = _approved_name_tokens(canon, plan)
    tok2chars = _token_to_characters(canon)
    required_beats = canon.get("required_beats") or {}
    embargo_list = canon.get("embargo") or []
    knowledge_gates = canon.get("knowledge_gates") or {}
    doc_contents = canon.get("document_contents") or {}
    continuity = canon.get("continuity") or {}
    contradiction_patterns = continuity.get("contradiction_patterns") or []
    ticket_registry = continuity.get("ticket_registry") or {}
    enforce_registry = bool(pack.get("numbered_registry")) or bool(ticket_registry)

    scenes_to_check = [s for s in scenes if scene_id is None or s["id"] == scene_id]
    texts: dict[str, str] = {}

    for sc in scenes_to_check:
        sid = str(sc["id"])
        status = sc.get("status", "planned")
        md_path = md_map.get(sid)
        if md_path is None or not md_path.is_file():
            if status in {"drafted", "locked"}:
                errors.append(
                    issue("PLAN", sid, f"scene status is '{status}' but no {sid}-*.md found in {folder}/")
                )
            continue
        text = md_path.read_text(encoding="utf-8")
        texts[sid] = text

        # 1. REQUIRED beats
        for beat in required_beats.get(sid) or []:
            if isinstance(beat, str) and beat and not _contains_term(text, beat):
                errors.append(issue("REQUIRED", sid, f"required beat missing: '{beat}'"))

        # 2. EMBARGO
        pos = s_idx[sid]
        for emb in embargo_list:
            if not isinstance(emb, dict):
                continue
            rev = emb.get("reveal_scene")
            term = emb.get("term") or emb.get("pattern") or ""
            secret = emb.get("secret") or emb.get("why") or ""
            if rev in s_idx and pos < s_idx[rev] and term and _contains_term(text, str(term)):
                errors.append(
                    issue(
                        "EMBARGO",
                        sid,
                        f"embargoed term '{term}' appeared before reveal scene {rev}"
                        + (f" ({secret})" if secret else ""),
                    )
                )

        # 3. ROSTER (speaker check) & NAME (multi-occurrence unapproved proper noun)
        avatars = set(sc.get("avatars") or [])
        if tok2chars:
            narration_text = QUOTED_SPAN_RE.sub(" ", text)
            for sp_match in SPEAKER_RE.finditer(narration_text):
                speaker = sp_match.group(1) or sp_match.group(2)
                if speaker in tok2chars and not (tok2chars[speaker] & avatars):
                    errors.append(
                        issue("ROSTER", sid, f"'{speaker}' speaks in {sid} but is not listed in scene.avatars")
                    )

        noun_counts = _mid_sentence_proper_nouns(text)
        for word, count in sorted(noun_counts.items()):
            if count < 2:
                continue
            if word in approved_tokens or word.rstrip("s") in approved_tokens:
                continue
            warnings.append(
                issue("NAME", sid, f"unapproved proper name '{word}' appears {count} times in {sid}")
            )

        # 4. KNOW-GATE
        if isinstance(knowledge_gates, dict):
            char_names_in_scene = set(avatars)
            if sc.get("pov"):
                char_names_in_scene.add(str(sc["pov"]))
            for word in re.findall(r"\b([A-Z][a-z]{2,})\b", text):
                if word in tok2chars:
                    char_names_in_scene.update(tok2chars[word])

            for char_name, gate_map in knowledge_gates.items():
                if not isinstance(gate_map, dict):
                    continue
                if char_names_in_scene and char_name not in char_names_in_scene:
                    # Also match first-name prefix if pov is e.g. "Nora Hale"
                    if not any(char_name.startswith(c) or c.startswith(char_name) for c in char_names_in_scene):
                        continue
                for phrase, rev in gate_map.items():
                    if rev in s_idx and pos < s_idx[rev] and _contains_term(text, str(phrase)):
                        errors.append(
                            issue(
                                "KNOW-GATE",
                                sid,
                                f"'{char_name}' asserts '{phrase}' before reveal scene {rev}",
                            )
                        )

        # 5. CONTINUITY contradiction patterns
        for pat_entry in contradiction_patterns:
            if isinstance(pat_entry, str):
                pattern, why = pat_entry, ""
                before_scene = None
            elif isinstance(pat_entry, dict):
                pattern = str(pat_entry.get("pattern") or "")
                why = str(pat_entry.get("why") or "")
                before_scene = pat_entry.get("before_scene")
            else:
                continue
            if not pattern:
                continue
            if before_scene and before_scene in s_idx and pos >= s_idx[before_scene]:
                continue
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                errors.append(
                    issue(
                        "CONTINUITY",
                        sid,
                        f"contradiction pattern matched '{m.group(0)}'" + (f" — {why}" if why else ""),
                    )
                )

        # 6. Optional REGISTRY (only when pack.numbered_registry or canon ticket_registry is non-empty)
        if enforce_registry:
            known_tickets = {str(k) for k in ticket_registry}
            for tm in re.finditer(r"\b[Tt]icket\s+#?(\d+)\b", text):
                tnum = tm.group(1)
                if tnum not in known_tickets:
                    errors.append(
                        issue("REGISTRY", sid, f"unregistered ticket #{tnum} not in canon continuity.ticket_registry")
                    )

    # 7. DOCS (document_contents checks)
    if isinstance(doc_contents, dict):
        for doc_key, spec in doc_contents.items():
            if not isinstance(spec, dict):
                continue
            must = spec.get("must_contain")
            req_list = [must] if isinstance(must, str) else list(must or [])
            for target_sid in spec.get("scenes") or []:
                if scene_id is not None and target_sid != scene_id:
                    continue
                if target_sid not in texts:
                    continue
                for phrase in req_list:
                    if phrase and not _contains_term(texts[target_sid], str(phrase)):
                        errors.append(
                            issue(
                                "DOCS",
                                str(target_sid),
                                f"document '{doc_key}' missing required phrase '{phrase}'",
                            )
                        )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "book_id": plan.get("book_id") or book_dir.name,
            "folder": folder,
            "scenes_checked": len(texts),
            "scenes_total": len(scenes),
        },
    }


def format_regression(report: dict[str, Any]) -> str:
    """Format a run_regression report into a readable summary."""
    stats = report.get("stats") or {}
    errors = report.get("errors") or []
    warnings = report.get("warnings") or []
    status = "PASS" if report.get("ok") else f"FAIL ({len(errors)} error(s))"

    lines = [
        f"=== Story Regression: {stats.get('book_id', '?')} ({stats.get('folder', 'working-copy')}) [{status}] ===",
        f"  scenes checked: {stats.get('scenes_checked', 0)}/{stats.get('scenes_total', 0)}",
    ]
    for err in errors:
        lines.append(f"  ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in warnings:
        lines.append(f"  WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    return "\n".join(lines)
