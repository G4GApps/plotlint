"""Command-line interface for PlotLint."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import context as ctx
from . import scaffold
from .audio import check_audio_environment, proof_scene
from .plan import (
    check_timeline,
    format_chapter_brief,
    format_regression,
    format_report,
    format_scene_brief,
    format_series_report,
    format_timeline,
    lint_book,
    lint_series,
    lock_scene,
    migrate_v1_to_v2,
    object_sweep,
    promise_scan,
    run_regression,
    slice_chapter,
    slice_scene,
)
from .marketing import (
    check_slate,
    check_spoilers,
    format_slate_report,
    format_spoiler_report,
)
from .prose import (
    analyze_word_heat,
    check_bleed,
    check_ceilings,
    check_name,
    draw_names,
    format_bleed,
    format_ceilings,
    format_scrub_report,
    format_word_heat,
    resolve_scrub_config,
    scrub_book,
    scrub_text,
)
from .prose._common import resolve_prose_files
from .publish import build_docx, build_epub, build_print_pdf, build_txt, export_bundle, sync_to_press


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (set, frozenset)):
        return sorted(obj, key=str)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _emit(payload: Any, text: str, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=_json_default))
    else:
        print(text)


def _resolve_workspace(workspace_arg: str | None) -> Path:
    if workspace_arg is not None:
        target = Path(workspace_arg).resolve()
        ws = ctx.find_workspace_root(target)
        if ws is not None:
            return ws
        if (target / "authors").is_dir() and (target / "series").is_dir():
            return target
        raise ctx.BookContextError(f"Workspace not found at '{workspace_arg}'.")
    ws = ctx.find_workspace_root(Path.cwd())
    if ws is None:
        raise ctx.BookContextError("Current directory is not inside a PlotLint workspace (pass --workspace DIR).")
    return ws


def _resolve_prose_target(targets: list[str], usage: str) -> Path | list[Path]:
    if not targets:
        return ctx.cli_book(None, usage)
    if len(targets) == 1:
        p = Path(targets[0])
        if p.exists():
            return p
        return ctx.cli_book(targets[0], usage)
    resolved: list[Path] = []
    for item in targets:
        p = Path(item)
        if not p.exists():
            raise FileNotFoundError(f"Path not found: {item}")
        resolved.append(p)
    return resolved


# ---------------------------------------------------------------------------
# Workspace & scaffolding handlers
# ---------------------------------------------------------------------------


def _cmd_init(args: argparse.Namespace) -> int:
    if args.series and not args.author:
        raise ValueError("--series requires --author when initializing a workspace.")
    ws = scaffold.init_workspace(
        args.dir,
        author_name=args.author,
        series_title=args.series,
        genre_pack=args.genre,
    )
    payload = {
        "ok": True,
        "workspace": str(ws),
        "author": args.author,
        "series": args.series,
        "genre_pack": args.genre,
    }
    _emit(payload, f"Initialized PlotLint workspace: {ws}", as_json=args.json)
    return 0


def _cmd_new_author(args: argparse.Namespace) -> int:
    ws = _resolve_workspace(args.workspace)
    adir = scaffold.new_author(ws, args.name)
    payload = {"ok": True, "author_dir": str(adir), "slug": adir.name, "name": args.name}
    _emit(payload, f"Created author '{adir.name}': {adir}", as_json=args.json)
    return 0


def _cmd_new_series(args: argparse.Namespace) -> int:
    ws = _resolve_workspace(args.workspace)
    sdir = scaffold.new_series(ws, args.title, author_slug=args.author, genre_pack=args.genre)
    payload = {
        "ok": True,
        "series_dir": str(sdir),
        "slug": sdir.name,
        "title": args.title,
        "author": args.author,
        "genre_pack": args.genre,
    }
    _emit(payload, f"Created series '{sdir.name}': {sdir}", as_json=args.json)
    return 0


def _cmd_new_book(args: argparse.Namespace) -> int:
    ws = _resolve_workspace(args.workspace)
    bdir = scaffold.new_book(ws, args.series, args.title, number=args.number)
    payload = {
        "ok": True,
        "book_dir": str(bdir),
        "book_id": bdir.name,
        "series": args.series,
        "number": args.number,
        "title": args.title,
    }
    _emit(payload, f"Created book '{bdir.name}': {bdir}", as_json=args.json)
    return 0


def _cmd_new_scene(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint new scene <title> [--book PATH]")
    scene = scaffold.new_scene(
        book_dir,
        args.title,
        act=args.act,
        chapter=args.chapter,
        pov=args.pov,
    )
    payload = {"ok": True, "book_dir": str(book_dir), "scene": scene}
    _emit(
        payload,
        f"Created scene {scene['id']} ({scene['title']}) in {book_dir}",
        as_json=args.json,
    )
    return 0


def _format_status(st: dict[str, Any]) -> str:
    lines = [
        f"=== Book Status: {st['title']} ({st['book_id']}) [v{st['schema_version']}] ===",
        (
            f"  scenes: {st['total_scenes']} | chapters: {st['total_chapters']} | "
            f"drafted: {st['drafted']} | locked: {st['locked']} | words: {st['total_words']}"
        ),
    ]
    for sc in st.get("scenes", []):
        ch_lbl = f"Ch {sc['chapter']}" if sc.get("chapter") is not None else "Ch -"
        lines.append(
            f"  {sc['id']} [{sc['state']:<7}] ({sc.get('act', '')}/{ch_lbl}) "
            f"{sc.get('title', '')} — {sc['words']}w"
        )
    return "\n".join(lines)


def _cmd_status(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint status [book]")
    st = scaffold.book_status(book_dir)
    _emit(st, _format_status(st), as_json=args.json)
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint check [book]")
    lint_res = lint_book(book_dir)
    reg_res = run_regression(book_dir, folder=args.folder)
    tl_res = check_timeline(book_dir)
    scrub_res = scrub_book(book_dir, folder=args.folder)
    all_ok = bool(
        lint_res.get("ok")
        and reg_res.get("ok")
        and tl_res.get("ok")
        and scrub_res.get("ok")
    )
    payload = {
        "ok": all_ok,
        "book_dir": str(book_dir),
        "folder": args.folder,
        "lint": lint_res,
        "regression": reg_res,
        "timeline": tl_res,
        "scrub": scrub_res,
    }
    text = "\n\n".join(
        [
            format_report(lint_res),
            format_regression(reg_res),
            format_timeline(tl_res),
            format_scrub_report(scrub_res),
            f"=== Overall Check: {'PASS' if all_ok else 'FAIL'} ===",
        ]
    )
    _emit(payload, text, as_json=args.json)
    return 0 if all_ok else 1


# ---------------------------------------------------------------------------
# Plan handlers
# ---------------------------------------------------------------------------


def _cmd_plan_lint(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint plan lint [book]")
    report = lint_book(book_dir)
    _emit(report, format_report(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_plan_slice(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint plan slice <book> (--scene S01 | --chapter 1)")
    if args.scene is not None:
        brief = slice_scene(book_dir, args.scene)
        text = format_scene_brief(brief)
    else:
        brief = slice_chapter(book_dir, args.chapter)
        text = format_chapter_brief(brief)
    _emit(brief, text, as_json=args.json)
    return 0


def _cmd_plan_regression(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint plan regression [book]")
    report = run_regression(book_dir, folder=args.folder, scene_id=args.scene)
    _emit(report, format_regression(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_plan_timeline(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint plan timeline [book]")
    report = check_timeline(book_dir)
    _emit(report, format_timeline(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_plan_series(args: argparse.Namespace) -> int:
    report = lint_series(args.series_dir)
    _emit(report, format_series_report(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _format_sweep(obj_res: dict[str, Any], prom_res: dict[str, Any]) -> str:
    ok = bool(obj_res.get("ok") and prom_res.get("ok"))
    obj_stats = obj_res.get("stats") or {}
    prom_stats = prom_res.get("stats") or {}
    lines = [
        f"=== Plan Sweep: {obj_stats.get('book_id', '?')} [{'PASS' if ok else 'FAIL'}] ===",
        f"  object_sweep: {obj_stats.get('items_checked', 0)} item(s), {len(obj_res.get('errors') or [])} error(s)",
    ]
    for err in obj_res.get("errors") or []:
        lines.append(f"    ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in obj_res.get("warnings") or []:
        lines.append(f"    WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    lines.append(
        f"  promise_scan: {prom_stats.get('threads_tracked', 0)} thread(s), "
        f"{len(prom_res.get('errors') or [])} error(s), "
        f"{prom_stats.get('prose_candidates', 0)} deferral candidate(s)"
    )
    for err in prom_res.get("errors") or []:
        lines.append(f"    ERROR [{err['code']}] ({err['scope']}): {err['message']}")
    for warn in prom_res.get("warnings") or []:
        lines.append(f"    WARN  [{warn['code']}] ({warn['scope']}): {warn['message']}")
    return "\n".join(lines)


def _cmd_plan_sweep(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint plan sweep [book]")
    obj_res = object_sweep(book_dir)
    prom_res = promise_scan(book_dir)
    ok = bool(obj_res.get("ok") and prom_res.get("ok"))
    payload = {
        "ok": ok,
        "book_dir": str(book_dir),
        "object_sweep": obj_res,
        "promise_scan": prom_res,
    }
    _emit(payload, _format_sweep(obj_res, prom_res), as_json=args.json)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# Prose craft & names handlers
# ---------------------------------------------------------------------------


def _run_scrub_files(
    files: list[Path],
    config: dict[str, Any],
    *,
    strip_yaml: bool,
    tense: str | None,
) -> dict[str, Any]:
    if len(files) == 1:
        path = files[0]
        raw = path.read_text(encoding="utf-8")
        return scrub_text(
            raw,
            config,
            tense=tense,
            path_label=path.name,
            strip_yaml=strip_yaml,
        )

    file_results: list[dict[str, Any]] = []
    all_hits: list[dict[str, Any]] = []
    all_reports: list[dict[str, Any]] = []
    total_words = 0
    for path in files:
        raw = path.read_text(encoding="utf-8")
        res = scrub_text(
            raw,
            config,
            tense=tense,
            path_label=path.name,
            strip_yaml=strip_yaml,
        )
        file_results.append({"path": str(path), **res})
        all_hits.extend(res["hits"])
        all_reports.extend(res["reports"])
        total_words += res["stats"]["words"]

    return {
        "ok": len(all_hits) == 0,
        "config": config,
        "files": file_results,
        "hits": all_hits,
        "reports": all_reports,
        "stats": {
            "files": len(file_results),
            "words": total_words,
            "hits_count": len(all_hits),
            "reports_count": len(all_reports),
        },
    }


def _cmd_scrub(args: argparse.Namespace) -> int:
    paths: list[str] = list(args.paths or [])
    if not paths:
        book_dir = ctx.cli_book(args.book, "plotlint scrub <paths>... [--book DIR]")
        if args.config is None:
            report = scrub_book(
                book_dir,
                folder=args.folder,
                strip_yaml=args.strip_frontmatter,
                tense=args.tense,
            )
        else:
            files = ctx.scene_files(book_dir, folder=args.folder)
            cfg = resolve_scrub_config(book_dir, explicit_config=args.config)
            report = _run_scrub_files(files, cfg, strip_yaml=args.strip_frontmatter, tense=args.tense)
    elif len(paths) == 1 and args.config is None and args.book is None:
        single = Path(paths[0])
        if not single.exists():
            book_dir = ctx.cli_book(paths[0], "plotlint scrub <paths>...")
            report = scrub_book(
                book_dir,
                folder=args.folder,
                strip_yaml=args.strip_frontmatter,
                tense=args.tense,
            )
        elif single.is_dir() and (ctx.find_book_root(single) == single.resolve()):
            report = scrub_book(
                single,
                folder=args.folder,
                strip_yaml=args.strip_frontmatter,
                tense=args.tense,
            )
        else:
            files, resolved_book = resolve_prose_files(single, folder=args.folder)
            if not files:
                raise FileNotFoundError(f"No prose files found at '{paths[0]}'.")
            anchor = resolved_book or files[0]
            cfg = resolve_scrub_config(anchor)
            report = _run_scrub_files(files, cfg, strip_yaml=args.strip_frontmatter, tense=args.tense)
    else:
        files: list[Path] = []
        for item in paths:
            p = Path(item)
            if not p.exists():
                raise FileNotFoundError(f"Path not found: {item}")
            if p.is_dir():
                sub_files, _ = resolve_prose_files(p, folder=args.folder)
                files.extend(sub_files)
            else:
                files.append(p)
        if not files:
            raise FileNotFoundError("No prose files matched the given paths.")
        anchor = ctx.cli_book(args.book, "plotlint scrub ...") if args.book else (ctx.find_book_root(files[0]) or files[0])
        cfg = resolve_scrub_config(anchor, explicit_config=args.config)
        report = _run_scrub_files(files, cfg, strip_yaml=args.strip_frontmatter, tense=args.tense)

    _emit(report, format_scrub_report(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_bleed(args: argparse.Namespace) -> int:
    target = _resolve_prose_target(list(args.targets or []), "plotlint bleed [book]")
    report = check_bleed(target, min_ngram=args.min_ngram)
    _emit(report, format_bleed(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_heat(args: argparse.Namespace) -> int:
    target = _resolve_prose_target(list(args.targets or []), "plotlint heat [book]")
    report = analyze_word_heat(target, top_n=args.top)
    _emit(report, format_word_heat(report), as_json=args.json)
    return 0


def _cmd_ceilings(args: argparse.Namespace) -> int:
    target = _resolve_prose_target(list(args.targets or []), "plotlint ceilings [book]")
    report = check_ceilings(target)
    _emit(report, format_ceilings(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_names_draw(args: argparse.Namespace) -> int:
    book_dir = (
        ctx.cli_book(args.book, "plotlint names draw [--book DIR]")
        if args.book is not None
        else ctx.find_book_root(Path.cwd())
    )
    drawn = draw_names(
        count=args.count,
        gender=args.gender,
        role=args.role,
        book_root=book_dir,
        seed=args.seed,
    )
    payload = {"ok": True, "count": len(drawn), "names": drawn}
    lines = [f"Drew {len(drawn)} candidate name(s):"]
    for item in drawn:
        lines.append(f"  - {item['name']} ({item.get('gender', item.get('role', ''))}, {item.get('source', '')})")
    _emit(payload, "\n".join(lines), as_json=args.json)
    return 0


def _cmd_names_check(args: argparse.Namespace) -> int:
    book_dir = (
        ctx.cli_book(args.book, "plotlint names check <name> [--book DIR]")
        if args.book is not None
        else ctx.find_book_root(Path.cwd())
    )
    res = check_name(args.name, book_root=book_dir)
    status = "CLEAR" if res["ok"] else f"COLLISION ({len(res['collisions'])})"
    lines = [
        f"Name check '{res['candidate']}': {status}",
        f"  soundex={res['soundex']} metaphone={res['metaphone']}",
    ]
    for col in res["collisions"]:
        lines.append(f"  - [{col['type']}] {col['reason']}")
    _emit(res, "\n".join(lines), as_json=args.json)
    return 0 if res.get("ok") else 1


# ---------------------------------------------------------------------------
# Lock & migrate handlers
# ---------------------------------------------------------------------------


def _scrub_scene_for_lock(scene_path: Path) -> dict[str, Any]:
    cfg = resolve_scrub_config(scene_path)
    res = scrub_text(scene_path.read_text(encoding="utf-8"), cfg, path_label=scene_path.name)
    errs = [
        {
            "message": f"[{h['rule']}] L{h.get('line', 0)}: {h.get('fragment', '')} — {h.get('note', '')}"
        }
        for h in res.get("hits", [])
    ]
    return {"ok": bool(res.get("ok")), "errors": errs, "stats": res.get("stats", {})}


def _cmd_lock(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint lock <scene_id> [book]")
    res = lock_scene(
        book_dir,
        args.scene_id,
        force=args.force,
        scrub_checker=_scrub_scene_for_lock,
    )
    if res.get("locked"):
        summary = f"Locked {res['scene_id']} -> {res.get('manuscript_path', '')}"
        if res.get("forced"):
            summary += " (forced)"
    else:
        err_lines = [f"  ERROR [{e['code']}] ({e['scope']}): {e['message']}" for e in res.get("errors") or []]
        summary = "\n".join([f"Failed to lock {res['scene_id']}:", *err_lines])
    _emit(res, summary, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_migrate_v1(args: argparse.Namespace) -> int:
    res = migrate_v1_to_v2(args.v1_book, args.out, overwrite=args.overwrite)
    text = (
        f"Migrated v1 -> v2: {res['scenes_migrated']} scene(s), "
        f"{res['chapters_migrated']} chapter(s), {res['files_copied']} file(s) -> {res['out_dir']}"
    )
    _emit(res, text, as_json=args.json)
    return 0


# ---------------------------------------------------------------------------
# Build & export handlers
# ---------------------------------------------------------------------------


def _cmd_build_epub(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint build epub [book]")
    res = build_epub(
        book_dir,
        out_path=args.out,
        source=args.source,
        smart_quotes=not args.no_smart_quotes,
    )
    text = f"Built EPUB: {res['path']} ({res['chapters']} ch, {res['words']} words, {res['bytes']} bytes)"
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_build_docx(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint build docx [book]")
    res = build_docx(
        book_dir,
        out_path=args.out,
        source=args.source,
        smart_quotes=not args.no_smart_quotes,
    )
    text = f"Built DOCX: {res['path']} ({res['chapters']} ch, {res['words']} words, {res['bytes']} bytes)"
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_build_txt(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint build txt [book]")
    res = build_txt(
        book_dir,
        out_path=args.out,
        source=args.source,
        verify=args.verify,
    )
    if args.verify:
        status = "MATCHES" if res.get("matches_existing") else "MISMATCH"
        text = f"TXT verify [{status}]: {res['path']}"
    else:
        text = f"Built TXT: {res['path']} ({res['chapters']} ch, {res['words']} words, {res['bytes']} bytes)"
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_build_print(args: argparse.Namespace) -> int:
    book_dir = ctx.cli_book(args.book, "plotlint build print [book]")
    res = build_print_pdf(
        book_dir,
        out_path=args.out,
        trim=args.trim,
        source=args.source,
    )
    text = f"Built print PDF ({res['trim']}): {res['path']} ({res['chapters']} ch, {res['words']} words)"
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_export_bundle(args: argparse.Namespace) -> int:
    target = args.workspace_or_book or "."
    res = export_bundle(
        target,
        out_dir=args.out,
        include_artifacts=not args.no_artifacts,
        source=args.source,
    )
    text = (
        f"Exported Author Bundle ({res['books']} book(s), validated={res['validated']}): "
        f"{res['bundle_path']}"
    )
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_press_sync(args: argparse.Namespace) -> int:
    target = args.workspace_or_book or "."
    res = sync_to_press(
        target,
        press_site_dir=args.site_dir,
        press_bin=args.press_bin,
        source=args.source,
    )
    status = "OK" if res.get("ok") else "FAIL"
    details = "\n".join(part for part in (res.get("import_output"), res.get("check_output")) if part)
    text = f"Press sync [{status}] ({res['books']} book(s)) -> {res['press_site_dir']}"
    if details:
        text = f"{text}\n{details}"
    _emit(res, text, as_json=args.json)
    return 0 if res.get("ok") else 1


# ---------------------------------------------------------------------------
# Marketing, audio, and UI handlers
# ---------------------------------------------------------------------------


def _cmd_marketing_spoiler(args: argparse.Namespace) -> int:
    book_roots = [ctx.cli_book(args.book, "plotlint marketing spoiler <files>... [--book DIR]")] if args.book else None
    report = check_spoilers(args.files, book_roots=book_roots)
    _emit(report, format_spoiler_report(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_marketing_slate(args: argparse.Namespace) -> int:
    report = check_slate(args.files)
    _emit(report, format_slate_report(report), as_json=args.json)
    return 0 if report.get("ok") else 1


def _cmd_audio_env(args: argparse.Namespace) -> int:
    res = check_audio_environment()
    lines = [
        f"Audio environment: device={res['device']} platform={res['platform']} espeak-ng={res['espeak_ng']}",
        f"  available backends: {', '.join(res['available_backends']) or '(none)'}",
    ]
    if res.get("install_hint"):
        lines.append(f"  install hint: {res['install_hint']}")
    _emit(res, "\n".join(lines), as_json=args.json)
    return 0


def _cmd_audio_proof(args: argparse.Namespace) -> int:
    res = proof_scene(args.scene_file, out_wav=args.out, backend=args.backend)
    _emit(res, str(res.get("message") or res.get("status", "")), as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_ui(args: argparse.Namespace) -> int:
    from .ui.server import serve_ui

    target = args.workspace_or_book or "."
    serve_ui(
        target=target,
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
    )
    return 0


# ---------------------------------------------------------------------------
# Parser construction
# ---------------------------------------------------------------------------


def _add_scrub_parser(subparsers: Any, name: str, help_text: str) -> None:
    p = subparsers.add_parser(name, help=help_text)
    p.add_argument("paths", nargs="*", help="Markdown file(s), directory, or book root")
    p.add_argument("--book", help="Book directory or ID for config/context resolution")
    p.add_argument("--config", help="Explicit scrub-config.json path")
    p.add_argument("--strip-frontmatter", action="store_true", help="Strip YAML frontmatter before linting")
    p.add_argument("--tense", choices=["past", "present"], default=None, help="Enforce narrative tense")
    p.add_argument("--folder", default="working-copy", help="Scene folder when targeting a book")
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    p.set_defaults(func=_cmd_scrub)


def _add_bleed_parser(subparsers: Any, name: str, help_text: str) -> None:
    p = subparsers.add_parser(name, help=help_text)
    p.add_argument("targets", nargs="*", help="Book root or prose file(s)")
    p.add_argument("--min-ngram", type=int, default=5, help="Minimum shared n-gram length (default: 5)")
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    p.set_defaults(func=_cmd_bleed)


def _add_heat_parser(subparsers: Any, name: str, help_text: str) -> None:
    p = subparsers.add_parser(name, help=help_text)
    p.add_argument("targets", nargs="*", help="Book root or prose file(s)")
    p.add_argument("--top", type=int, default=20, help="Number of top content words (default: 20)")
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    p.set_defaults(func=_cmd_heat)


def _add_ceilings_parser(subparsers: Any, name: str, help_text: str) -> None:
    p = subparsers.add_parser(name, help=help_text)
    p.add_argument("targets", nargs="*", help="Book root or prose file(s)")
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    p.set_defaults(func=_cmd_ceilings)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plotlint",
        description="Scene-first Story Plan v2 plotting, continuity, prose craft linter, local UI, and publishing toolkit.",
    )
    sub = parser.add_subparsers(dest="command")

    # init
    p_init = sub.add_parser("init", help="Initialize a new PlotLint workspace")
    p_init.add_argument("dir", help="Target workspace directory")
    p_init.add_argument("--author", help="Initial author name")
    p_init.add_argument("--series", help="Initial series title (requires --author)")
    p_init.add_argument("--genre", default="cozy-mystery", help="Default genre pack slug (default: cozy-mystery)")
    p_init.add_argument("--json", action="store_true", help="Emit JSON output")
    p_init.set_defaults(func=_cmd_init)

    # new
    p_new = sub.add_parser("new", help="Scaffold an author, series, book, or scene")
    new_sub = p_new.add_subparsers(dest="new_command")
    p_new.set_defaults(_help_parser=p_new)

    p_na = new_sub.add_parser("author", help="Create a new author profile")
    p_na.add_argument("name", help="Author display name")
    p_na.add_argument("--workspace", help="Workspace directory")
    p_na.add_argument("--json", action="store_true", help="Emit JSON output")
    p_na.set_defaults(func=_cmd_new_author)

    p_ns = new_sub.add_parser("series", help="Create a new series")
    p_ns.add_argument("title", help="Series title")
    p_ns.add_argument("--author", required=True, help="Author slug")
    p_ns.add_argument("--genre", default="cozy-mystery", help="Genre pack slug (default: cozy-mystery)")
    p_ns.add_argument("--workspace", help="Workspace directory")
    p_ns.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ns.set_defaults(func=_cmd_new_series)

    p_nb = new_sub.add_parser("book", help="Create a new v2 scene-first book")
    p_nb.add_argument("title", help="Book title")
    p_nb.add_argument("--series", required=True, help="Series slug")
    p_nb.add_argument("--number", type=int, default=1, help="Book number in series (default: 1)")
    p_nb.add_argument("--workspace", help="Workspace directory")
    p_nb.add_argument("--json", action="store_true", help="Emit JSON output")
    p_nb.set_defaults(func=_cmd_new_book)

    p_nsc = new_sub.add_parser("scene", help="Append a new sequential SNN scene to a book")
    p_nsc.add_argument("title", help="Scene title")
    p_nsc.add_argument("--book", help="Book directory or ID")
    p_nsc.add_argument("--act", default="A1", help="Act ID (default: A1)")
    p_nsc.add_argument("--chapter", type=int, default=None, help="Chapter number")
    p_nsc.add_argument("--pov", default="", help="POV character name")
    p_nsc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_nsc.set_defaults(func=_cmd_new_scene)

    # status
    p_status = sub.add_parser("status", help="Show book scene/chapter/lock status")
    p_status.add_argument("book", nargs="?", help="Book directory or ID")
    p_status.add_argument("--json", action="store_true", help="Emit JSON output")
    p_status.set_defaults(func=_cmd_status)

    # check
    p_check = sub.add_parser("check", help="Run full story plan, regression, timeline, and prose checks")
    p_check.add_argument("book", nargs="?", help="Book directory or ID")
    p_check.add_argument("--folder", default="working-copy", help="Prose folder (default: working-copy)")
    p_check.add_argument("--json", action="store_true", help="Emit JSON output")
    p_check.set_defaults(func=_cmd_check)

    # plan
    p_plan = sub.add_parser("plan", help="Story Plan v2 linting, slicing, regression, timeline, and sweep tools")
    plan_sub = p_plan.add_subparsers(dest="plan_command")
    p_plan.set_defaults(_help_parser=p_plan)

    p_gl = plan_sub.add_parser("lint", help="Lint story-plan.json")
    p_gl.add_argument("book", nargs="?", help="Book directory or ID")
    p_gl.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gl.set_defaults(func=_cmd_plan_lint)

    p_gsl = plan_sub.add_parser("slice", help="Slice a scene or chapter drafting brief")
    p_gsl.add_argument("book", help="Book directory or ID")
    slice_grp = p_gsl.add_mutually_exclusive_group(required=True)
    slice_grp.add_argument("--scene", help="Scene ID (e.g. S01)")
    slice_grp.add_argument("--chapter", type=int, help="Chapter number")
    p_gsl.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gsl.set_defaults(func=_cmd_plan_slice)

    p_gr = plan_sub.add_parser("regression", help="Run structural regression against canon.json")
    p_gr.add_argument("book", nargs="?", help="Book directory or ID")
    p_gr.add_argument("--scene", help="Restrict regression to a single scene ID")
    p_gr.add_argument("--folder", default="working-copy", help="Prose folder (default: working-copy)")
    p_gr.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gr.set_defaults(func=_cmd_plan_regression)

    p_gt = plan_sub.add_parser("timeline", help="Validate story/timeline.md chronology and clock")
    p_gt.add_argument("book", nargs="?", help="Book directory or ID")
    p_gt.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gt.set_defaults(func=_cmd_plan_timeline)

    p_gse = plan_sub.add_parser("series", help="Lint series-plan.json and cross-book threads")
    p_gse.add_argument("series_dir", help="Series directory")
    p_gse.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gse.set_defaults(func=_cmd_plan_series)

    p_gsw = plan_sub.add_parser("sweep", help="Run object sweep and promise scan")
    p_gsw.add_argument("book", nargs="?", help="Book directory or ID")
    p_gsw.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gsw.set_defaults(func=_cmd_plan_sweep)

    # scrub + top-level bleed / heat / ceilings + craft group
    _add_scrub_parser(sub, "scrub", "Run style-pack and law-chain prose scrubber")
    _add_bleed_parser(sub, "bleed", "Detect cross-scene verbatim phrase echoes")
    _add_heat_parser(sub, "heat", "Analyze content-word frequencies, spikes, and crutches")
    _add_ceilings_parser(sub, "ceilings", "Check paragraph, sentence, and dialogue-tag rhythm ceilings")

    p_craft = sub.add_parser("craft", help="Prose craft diagnostics (scrub, bleed, heat, ceilings)")
    craft_sub = p_craft.add_subparsers(dest="craft_command")
    p_craft.set_defaults(_help_parser=p_craft)
    _add_scrub_parser(craft_sub, "scrub", "Run style-pack and law-chain prose scrubber")
    _add_bleed_parser(craft_sub, "bleed", "Detect cross-scene verbatim phrase echoes")
    _add_heat_parser(craft_sub, "heat", "Analyze content-word frequencies, spikes, and crutches")
    _add_ceilings_parser(craft_sub, "ceilings", "Check paragraph, sentence, and dialogue-tag rhythm ceilings")

    # names
    p_names = sub.add_parser("names", help="Cast name corpus drawer and collision checker")
    names_sub = p_names.add_subparsers(dest="names_command")
    p_names.set_defaults(_help_parser=p_names)

    p_nd = names_sub.add_parser("draw", help="Draw collision-free candidate names from corpus")
    p_nd.add_argument("--count", type=int, default=6, help="Number of names to draw (default: 6)")
    p_nd.add_argument("--gender", help="Gender pool (any, m, f)")
    p_nd.add_argument("--role", help="Name role (cast, first, surname)")
    p_nd.add_argument("--book", help="Book directory or ID for collision filtering")
    p_nd.add_argument("--seed", type=int, default=None, help="Random seed")
    p_nd.add_argument("--json", action="store_true", help="Emit JSON output")
    p_nd.set_defaults(func=_cmd_names_draw)

    p_nc = names_sub.add_parser("check", help="Check a candidate name for canon/phonetic collisions")
    p_nc.add_argument("name", help="Candidate name")
    p_nc.add_argument("--book", help="Book directory or ID")
    p_nc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_nc.set_defaults(func=_cmd_names_check)

    # lock
    p_lock = sub.add_parser("lock", help="Gate and lock a scene from working-copy/ to manuscript/")
    p_lock.add_argument("scene_id", help="Scene ID (e.g. S01)")
    p_lock.add_argument("book", nargs="?", help="Book directory or ID")
    p_lock.add_argument("--force", action="store_true", help="Lock even if gate checks report errors")
    p_lock.add_argument("--json", action="store_true", help="Emit JSON output")
    p_lock.set_defaults(func=_cmd_lock)

    # migrate-v1
    p_mig = sub.add_parser("migrate-v1", help="Migrate a v1 chapter-keyed book to v2 scene-first layout")
    p_mig.add_argument("v1_book", help="Source v1 book directory")
    p_mig.add_argument("--out", required=True, help="Output v2 book directory")
    p_mig.add_argument("--overwrite", action="store_true", help="Overwrite non-empty output directory")
    p_mig.add_argument("--json", action="store_true", help="Emit JSON output")
    p_mig.set_defaults(func=_cmd_migrate_v1)

    # build
    p_build = sub.add_parser("build", help="Build EPUB, DOCX, plain text, or print PDF deliverables")
    build_sub = p_build.add_subparsers(dest="build_command")
    p_build.set_defaults(_help_parser=p_build)

    p_be = build_sub.add_parser("epub", help="Build a validated EPUB 3.0 archive")
    p_be.add_argument("book", nargs="?", help="Book directory or ID")
    p_be.add_argument("--out", help="Output .epub file path")
    p_be.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_be.add_argument("--no-smart-quotes", action="store_true", help="Disable typographic smart quotes")
    p_be.add_argument("--json", action="store_true", help="Emit JSON output")
    p_be.set_defaults(func=_cmd_build_epub)

    p_bd = build_sub.add_parser("docx", help="Build a standard-manuscript OOXML .docx archive")
    p_bd.add_argument("book", nargs="?", help="Book directory or ID")
    p_bd.add_argument("--out", help="Output .docx file path")
    p_bd.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_bd.add_argument("--no-smart-quotes", action="store_true", help="Disable typographic smart quotes")
    p_bd.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bd.set_defaults(func=_cmd_build_docx)

    p_bt = build_sub.add_parser("txt", help="Build a formatted plain-text manuscript")
    p_bt.add_argument("book", nargs="?", help="Book directory or ID")
    p_bt.add_argument("--out", help="Output .txt file path")
    p_bt.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_bt.add_argument("--verify", action="store_true", help="Verify existing .txt matches rendered output")
    p_bt.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bt.set_defaults(func=_cmd_build_txt)

    p_bp = build_sub.add_parser("print", help="Build a print-ready interior PDF (requires plotlint[print])")
    p_bp.add_argument("book", nargs="?", help="Book directory or ID")
    p_bp.add_argument("--out", help="Output .pdf file path")
    p_bp.add_argument("--trim", choices=["5x8", "5.5x8.5", "6x9"], default="5x8")
    p_bp.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_bp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bp.set_defaults(func=_cmd_build_print)

    # export-bundle
    p_eb = sub.add_parser("export-bundle", help="Export an Author Bundle v1 JSON and optional artifacts")
    p_eb.add_argument("workspace_or_book", nargs="?", default=".", help="Workspace or book directory")
    p_eb.add_argument("--out", help="Output bundle directory")
    p_eb.add_argument("--no-artifacts", action="store_true", help="Skip EPUB/TXT artifact generation")
    p_eb.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_eb.add_argument("--json", action="store_true", help="Emit JSON output")
    p_eb.set_defaults(func=_cmd_export_bundle)

    # press-sync
    p_ps = sub.add_parser("press-sync", help="Export Author Bundle v1 and import + check in PlotLint Press")
    p_ps.add_argument("workspace_or_book", nargs="?", default=".", help="Workspace or book directory")
    p_ps.add_argument("--site-dir", help="Target PlotLint Press site directory (defaults to plotlint.json press_site_dir)")
    p_ps.add_argument("--press-bin", help="Path to plotlint-press executable")
    p_ps.add_argument("--source", choices=["auto", "working-copy", "manuscript"], default="auto")
    p_ps.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ps.set_defaults(func=_cmd_press_sync)

    # marketing
    p_mkt = sub.add_parser("marketing", help="Marketing spoiler and editorial slate checks")
    mkt_sub = p_mkt.add_subparsers(dest="marketing_command")
    p_mkt.set_defaults(_help_parser=p_mkt)

    p_ms = mkt_sub.add_parser("spoiler", help="Scan marketing markdown files for spoiler/embargo leaks")
    p_ms.add_argument("files", nargs="+", help="Marketing markdown file(s) or directory")
    p_ms.add_argument("--book", help="Book directory or ID for spoiler rule extraction")
    p_ms.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ms.set_defaults(func=_cmd_marketing_spoiler)

    p_msl = mkt_sub.add_parser("slate", help="Validate editorial slate markdown frontmatter and limits")
    p_msl.add_argument("files", nargs="+", help="Slate markdown file(s) or directory")
    p_msl.add_argument("--json", action="store_true", help="Emit JSON output")
    p_msl.set_defaults(func=_cmd_marketing_slate)

    # audio
    p_aud = sub.add_parser("audio", help="Audiobook proofing environment and TTS synthesis")
    aud_sub = p_aud.add_subparsers(dest="audio_command")
    p_aud.set_defaults(_help_parser=p_aud)

    p_ae = aud_sub.add_parser("env", help="Inspect optional TTS backends and espeak-ng availability")
    p_ae.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ae.set_defaults(func=_cmd_audio_env)

    p_ap = aud_sub.add_parser("proof", help="Prepare or synthesize a scene markdown file for audio proofing")
    p_ap.add_argument("scene_file", help="Scene markdown file path")
    p_ap.add_argument("--out", help="Output .wav file path")
    p_ap.add_argument("--backend", default="auto", help="TTS backend (auto, kokoro, audiblez, chatterbox)")
    p_ap.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ap.set_defaults(func=_cmd_audio_proof)

    # ui
    p_ui = sub.add_parser("ui", help="Launch the local PlotLint web workbench UI")
    p_ui.add_argument("workspace_or_book", nargs="?", default=".", help="Workspace or book directory")
    p_ui.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_ui.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_ui.add_argument("--no-open", action="store_true", help="Do not open a browser window automatically")
    p_ui.set_defaults(func=_cmd_ui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    func = getattr(args, "func", None)
    if func is None:
        help_target = getattr(args, "_help_parser", parser)
        help_target.print_help()
        return 2

    try:
        return int(func(args))
    except (
        ctx.BookContextError,
        FileNotFoundError,
        FileExistsError,
        ValueError,
        RuntimeError,
        ImportError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
