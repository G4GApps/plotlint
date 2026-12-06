"""Series Plan v1 validator and cross-book thread checker."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import context as ctx
from ._common import issue, read_json

VALID_THREAD_STATUSES = {"open", "active", "resolved"}


def _resolved_series_dir(series_dir: str | Path) -> Path:
    p = Path(series_dir).resolve()
    if p.is_file():
        p = p.parent
    if (p / "series-plan.json").is_file():
        return p
    found = ctx.series_dir_for(p)
    if found is not None:
        return found
    return p


def lint_series(series_dir: str | Path) -> dict[str, Any]:
    """Validate series-plan.json, book directories, cross-book threads, and book plans."""
    sdir = _resolved_series_dir(series_dir)
    plan_path = sdir / "series-plan.json"

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if not plan_path.is_file():
        errors.append(issue("SERIES-MISSING", str(sdir), "series-plan.json does not exist"))
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": {"series_dir": str(sdir)}}

    try:
        splan = read_json(plan_path)
    except ctx.BookContextError as exc:
        errors.append(issue("SERIES-JSON", str(plan_path), str(exc)))
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": {"series_dir": str(sdir)}}

    if splan.get("schema_version") != 1:
        errors.append(
            issue(
                "SERIES-SCHEMA",
                "schema_version",
                f"expected schema_version == 1, got {splan.get('schema_version')!r}",
            )
        )

    for req in ("series_id", "title"):
        val = splan.get(req)
        if not isinstance(val, str) or not val.strip():
            errors.append(issue("SERIES-SCHEMA", req, f"series-plan.{req} is missing or empty"))

    brief_obj = splan.get("brief")
    if not isinstance(brief_obj, dict):
        errors.append(issue("SERIES-BRIEF", "brief", "series brief is missing"))
    else:
        ci = brief_obj.get("premise_line")
        if not isinstance(ci, str) or not ci.strip():
            errors.append(
                issue("SERIES-BRIEF", "brief.premise_line", "premise_line is missing or empty")
            )
        stakes_obj = brief_obj.get("core_stakes")
        if not isinstance(stakes_obj, list):
            errors.append(issue("SERIES-BRIEF", "brief.core_stakes", "core_stakes must be a list"))

    books_raw = splan.get("books")
    books_by_id: dict[str, dict[str, Any]] = {}
    book_numbers: dict[str, int] = {}
    books_root = sdir / "books"

    if not isinstance(books_raw, list) or not books_raw:
        errors.append(issue("SERIES-BOOKS", "books", "series-plan books[] must be a non-empty list"))
    else:
        seen_nums: set[int] = set()
        for pos, b in enumerate(books_raw):
            if not isinstance(b, dict):
                errors.append(issue("SERIES-BOOKS", f"books[{pos}]", "book entry must be an object"))
                continue
            bid = str(b.get("book_id") or "").strip()
            scope = bid or f"books[{pos}]"
            if not bid:
                errors.append(issue("SERIES-BOOKS", scope, "book_id is missing or empty"))
                continue
            if bid in books_by_id:
                errors.append(issue("SERIES-BOOKS", scope, f"duplicate book_id '{bid}'"))
                continue
            books_by_id[bid] = b

            num = b.get("number")
            if not isinstance(num, int) or isinstance(num, bool) or num < 1:
                errors.append(issue("SERIES-BOOKS", scope, f"invalid book number {num!r}"))
            else:
                if num in seen_nums:
                    errors.append(issue("SERIES-BOOKS", scope, f"duplicate book number {num}"))
                seen_nums.add(num)
                book_numbers[bid] = num

            if not isinstance(b.get("title"), str) or not b["title"].strip():
                errors.append(issue("SERIES-BOOKS", scope, "book title is missing or empty"))

            bdir = books_root / bid
            if not bdir.is_dir():
                errors.append(issue("SERIES-BOOKS", scope, f"book directory '{bdir}' does not exist under books/"))
                continue

            sp_file = bdir / "story-plan.json"
            if not sp_file.is_file():
                errors.append(issue("SERIES-BOOK-PLAN", scope, f"missing story-plan.json in '{bdir}'"))
                continue

            try:
                bplan = read_json(sp_file)
            except ctx.BookContextError as exc:
                errors.append(issue("SERIES-BOOK-PLAN", scope, str(exc)))
                continue

            if bplan.get("schema_version") != 2:
                errors.append(
                    issue(
                        "SERIES-BOOK-PLAN",
                        scope,
                        f"book story-plan.json expected schema_version == 2, got {bplan.get('schema_version')!r}",
                    )
                )
            for key in ("brief", "acts", "scenes", "chapters"):
                val = bplan.get(key)
                if not val:
                    errors.append(
                        issue("SERIES-BOOK-PLAN", scope, f"book story-plan.json '{key}' is missing or empty")
                    )

    # Validate series_threads
    threads = splan.get("series_threads") or []
    if not isinstance(threads, list):
        errors.append(issue("SERIES-THREADS", "series_threads", "series_threads must be a list"))
        threads = []

    for pos, th in enumerate(threads):
        if not isinstance(th, dict):
            errors.append(issue("SERIES-THREADS", f"series_threads[{pos}]", "thread must be an object"))
            continue
        key = str(th.get("key") or "").strip()
        scope = key or f"series_threads[{pos}]"
        for req in ("key", "label", "intro_book"):
            if not isinstance(th.get(req), str) or not th[req].strip():
                errors.append(issue("SERIES-THREADS", scope, f"thread.{req} is missing or empty"))

        intro_book = str(th.get("intro_book") or "").strip()
        if intro_book and intro_book not in books_by_id:
            errors.append(
                issue("SERIES-THREADS", scope, f"intro_book '{intro_book}' is not listed in books[]")
            )

        status = th.get("status", "open")
        if status not in VALID_THREAD_STATUSES:
            errors.append(
                issue(
                    "SERIES-THREADS",
                    scope,
                    f"invalid thread status '{status}' (expected one of {sorted(VALID_THREAD_STATUSES)})",
                )
            )

        payoff_book = str(th.get("payoff_book") or "").strip()
        if status == "resolved" and not payoff_book:
            errors.append(
                issue(
                    "SERIES-THREADS",
                    scope,
                    "thread has status == 'resolved' but payoff_book is missing",
                )
            )
        if payoff_book:
            if payoff_book not in books_by_id:
                errors.append(
                    issue("SERIES-THREADS", scope, f"payoff_book '{payoff_book}' is not listed in books[]")
                )
            elif intro_book in book_numbers and payoff_book in book_numbers:
                if book_numbers[payoff_book] < book_numbers[intro_book]:
                    errors.append(
                        issue(
                            "SERIES-THREADS",
                            scope,
                            f"payoff_book '{payoff_book}' precedes intro_book '{intro_book}'",
                        )
                    )

    # Validate ensemble_arcs milestones
    for pos, arc in enumerate(splan.get("ensemble_arcs") or []):
        if not isinstance(arc, dict):
            continue
        char = str(arc.get("character") or f"ensemble_arcs[{pos}]")
        for req in ("character", "start_state", "end_state"):
            if not isinstance(arc.get(req), str) or not arc[req].strip():
                errors.append(issue("SERIES-ARCS", char, f"ensemble_arc.{req} is missing or empty"))
        for mbid in (arc.get("milestones") or {}):
            if mbid not in books_by_id:
                errors.append(
                    issue("SERIES-ARCS", char, f"milestone references unknown book_id '{mbid}'")
                )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "series_id": splan.get("series_id", sdir.name),
            "books_total": len(books_by_id),
            "threads_total": len(threads),
        },
    }


def format_series_report(report: dict[str, Any]) -> str:
    """Format a lint_series report into a readable summary."""
    stats = report.get("stats") or {}
    errors = report.get("errors") or []
    warnings = report.get("warnings") or []
    status = "VALID" if report.get("ok") else f"INVALID ({len(errors)} error(s))"

    lines = [
        f"=== Series Plan Lint: {stats.get('series_id', '?')} [{status}] ===",
        f"  books: {stats.get('books_total', 0)} | series threads: {stats.get('threads_total', 0)}",
    ]
    for err in errors:
        lines.append(f"  ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in warnings:
        lines.append(f"  WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    return "\n".join(lines)
