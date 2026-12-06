"""Dynamic spoiler and embargo guardrails for PlotLint marketing copy."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import context as ctx


def _term_to_pattern(term: str) -> str:
    """Convert a literal phrase into a case-insensitive boundary-aware regex pattern."""
    parts = [re.escape(part) for part in term.strip().split()]
    if not parts:
        return ""
    body = r"\s+".join(parts)
    first_char = term.strip()[0]
    last_char = term.strip()[-1]
    prefix = r"\b" if first_char.isalnum() or first_char == "_" else ""
    suffix = r"\b" if last_char.isalnum() or last_char == "_" else ""
    return f"{prefix}{body}{suffix}"


def _read_optional_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _make_rule(
    *,
    rule: str,
    term: str,
    pattern: str,
    reason: str,
    book: str = "",
) -> dict[str, str]:
    return {
        "rule": rule,
        "term": term,
        "pattern": pattern,
        "reason": reason,
        "book": book,
    }


def collect_spoiler_rules(
    book_roots: list[Path] | None = None,
    *,
    standing_patterns: list[tuple[str, str]] | None = None,
    block_killer_word: bool = True,
) -> list[dict[str, str]]:
    """Collect dynamic spoiler rules from story-plan.json, canon.json, and optional patterns."""
    if book_roots is None:
        roots = ctx.list_books()
        if not roots:
            found = ctx.find_book_root()
            if found is not None:
                roots = [found]
    else:
        roots = [Path(r) for r in book_roots]

    rules: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    def _add(entry: dict[str, str]) -> None:
        pat = entry.get("pattern", "")
        if not pat:
            return
        dedup_key = (entry["rule"], pat.lower(), entry["book"])
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            rules.append(entry)

    for root in roots:
        plan = _read_optional_json(root / "story-plan.json")
        canon = _read_optional_json(root / "canon.json")
        book_id = str(plan.get("book_id") or root.name)

        ant = plan.get("antagonist")
        if isinstance(ant, dict):
            name = str(ant.get("name") or "").strip()
            token = str(ant.get("token") or "").strip()
            if name:
                _add(
                    _make_rule(
                        rule="antagonist-name",
                        term=name,
                        pattern=_term_to_pattern(name),
                        reason=f"Reveals antagonist '{name}' ({book_id})",
                        book=book_id,
                    )
                )
            if token and token.lower() != name.lower():
                _add(
                    _make_rule(
                        rule="antagonist-token",
                        term=token,
                        pattern=_term_to_pattern(token),
                        reason=f"Reveals antagonist token '{token}' ({book_id})",
                        book=book_id,
                    )
                )

        embargo = canon.get("embargo")
        if isinstance(embargo, list):
            for item in embargo:
                if not isinstance(item, dict):
                    continue
                term = str(item.get("term") or "").strip()
                secret = str(item.get("secret") or "").strip()
                target = term or secret
                if not target:
                    continue
                reason = (
                    f"Embargoed spoiler ({book_id}): {secret}"
                    if secret
                    else f"Embargoed spoiler term '{target}' ({book_id})"
                )
                _add(
                    _make_rule(
                        rule="embargo",
                        term=target,
                        pattern=_term_to_pattern(target),
                        reason=reason,
                        book=book_id,
                    )
                )

    if block_killer_word:
        _add(
            _make_rule(
                rule="killer-word",
                term="killer",
                pattern=r"\bkiller\b",
                reason="Avoid 'killer' in marketing copy",
                book="",
            )
        )

    if standing_patterns:
        for pattern, reason in standing_patterns:
            if not pattern:
                continue
            _add(
                _make_rule(
                    rule="standing",
                    term=pattern,
                    pattern=pattern,
                    reason=reason,
                    book="",
                )
            )

    return rules


def _resolve_target_files(paths: list[str | Path] | str | Path) -> list[Path]:
    raw_list = [paths] if isinstance(paths, (str, Path)) else list(paths)
    files: list[Path] = []
    for item in raw_list:
        p = Path(item)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.md")))
        else:
            files.append(p)
    return files


def _discover_book_roots_for_files(files: list[Path]) -> list[Path] | None:
    roots = ctx.list_books()
    if roots:
        return roots
    for path in files:
        ws = ctx.find_workspace_root(path)
        if ws is not None:
            ws_books = ctx.list_books(ws)
            if ws_books:
                return ws_books
        broot = ctx.find_book_root(path)
        if broot is not None:
            return [broot]
    return None


def _is_allowed(
    path: Path,
    rule: dict[str, str],
    matched_text: str,
    allow: set[tuple[str, str]] | None,
) -> bool:
    if not allow:
        return False
    file_keys = {
        path.name.lower(),
        path.stem.lower(),
        str(path).lower(),
        str(path.resolve()).lower(),
        "*",
    }
    if rule.get("book"):
        file_keys.add(rule["book"].lower())
    term_keys = {
        rule.get("term", "").lower(),
        rule.get("pattern", "").lower(),
        matched_text.lower(),
    }
    for scope, allowed_term in allow:
        if scope.lower() in file_keys and allowed_term.lower() in term_keys:
            return True
    return False


def check_spoilers(
    paths: list[str | Path],
    *,
    book_roots: list[Path] | None = None,
    allow: set[tuple[str, str]] | None = None,
    extra_rules: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Scan markdown files line-by-line (including frontmatter) for spoiler leaks."""
    files = _resolve_target_files(paths)
    effective_roots = book_roots
    if effective_roots is None:
        effective_roots = _discover_book_roots_for_files(files)

    rules = collect_spoiler_rules(
        effective_roots,
        standing_patterns=extra_rules,
    )

    compiled: list[tuple[dict[str, str], re.Pattern[str]]] = []
    # Sort longest literal term first so full antagonist names subsume shorter tokens.
    for rule in sorted(rules, key=lambda r: len(r.get("term", "")), reverse=True):
        try:
            compiled.append((rule, re.compile(rule["pattern"], re.IGNORECASE)))
        except re.error:
            compiled.append((rule, re.compile(re.escape(rule["pattern"]), re.IGNORECASE)))

    hits: list[dict[str, Any]] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), 1):
            covered_spans: list[tuple[int, int]] = []
            for rule, regex in compiled:
                for match in regex.finditer(line):
                    start, end = match.span()
                    if any(cs <= start and end <= ce for cs, ce in covered_spans):
                        continue
                    covered_spans.append((start, end))
                    matched_text = match.group(0)
                    if _is_allowed(path, rule, matched_text, allow):
                        continue
                    hits.append(
                        {
                            "file": str(path),
                            "line": line_no,
                            "match": matched_text,
                            "term": rule["term"],
                            "rule": rule["rule"],
                            "reason": rule["reason"],
                            "book": rule["book"],
                            "snippet": line.strip()[:120],
                        }
                    )

    return {
        "ok": len(hits) == 0,
        "files_checked": len(files),
        "hits": hits,
    }


def format_spoiler_report(report: dict[str, Any]) -> str:
    """Format a check_spoilers result dict into a human-readable summary."""
    status = "PASS" if report.get("ok") else "FAIL"
    files_checked = report.get("files_checked", 0)
    hits = report.get("hits", [])
    lines = [f"=== spoiler_check ({status}): {files_checked} file(s), {len(hits)} hit(s) ==="]
    for hit in hits:
        lines.append(
            f"  [{hit.get('rule', 'spoiler')}] {hit.get('file', '')}:L{hit.get('line', 0)}: "
            f"'{hit.get('match', '')}' — {hit.get('reason', '')}"
        )
    return "\n".join(lines)
