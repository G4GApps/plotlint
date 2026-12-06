"""Pure-stdlib local HTTP server and JSON API for PlotLint Local Web Studio."""

from __future__ import annotations

import base64
import binascii
import datetime
import json
import math
import re
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import context as ctx
from .. import scaffold
from ..plan import (
    check_timeline,
    lint_book,
    lock_scene,
    object_sweep,
    promise_scan,
    run_regression,
    slice_scene,
)
from ..plan._common import VALID_DILEMMA, VALID_SHIFTS, VALID_TURN, read_json, scene_markdown_map, write_json
from ..prose import (
    analyze_word_heat,
    check_bleed,
    check_ceilings,
    check_name,
    draw_names,
    resolve_scrub_config,
    scrub_text,
)
from ..publish import build_epub, build_txt, export_bundle

STATIC_DIR = Path(__file__).resolve().parent / "static"

STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

MAX_BODY_BYTES = 10 * 1024 * 1024
MAX_COVER_BYTES = 5 * 1024 * 1024
VALID_BOOK_STATUSES = {"planned", "drafting", "ready", "published"}
COVER_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _json_sanitize(value: Any) -> Any:
    """Convert Paths and non-finite floats into strict RFC-8259 JSON-safe values."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): _json_sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_sanitize(v) for v in value]
    return value


def _first_param(query: dict[str, list[str]], key: str) -> str | None:
    vals = query.get(key)
    if not vals:
        return None
    val = vals[0].strip()
    return val or None


def _book_summary(bdir: Path) -> dict[str, Any]:
    """Build lightweight metadata entry for GET /api/workspace."""
    book_meta = read_json(bdir / "book.json") if (bdir / "book.json").is_file() else {}
    plan = read_json(bdir / "story-plan.json") if (bdir / "story-plan.json").is_file() else {}
    sdir = ctx.series_dir_for(bdir)
    series_meta = read_json(sdir / "series.json") if sdir and (sdir / "series.json").is_file() else {}

    series_slug = str(
        book_meta.get("series_slug")
        or series_meta.get("slug")
        or (sdir.name if sdir else "")
    )
    series_title = str(series_meta.get("title") or series_slug)
    return {
        "book_id": str(book_meta.get("book_id") or plan.get("book_id") or bdir.name),
        "title": str(book_meta.get("title") or plan.get("title") or bdir.name),
        "number": int(book_meta.get("number") or 1),
        "series": series_title,
        "series_slug": series_slug,
        "path": str(bdir),
        "status": str(book_meta.get("status") or "planned"),
    }


def _workspace_series(ws: Path | None) -> list[dict[str, Any]]:
    """Return series metadata dicts under workspace/series/*."""
    if ws is None or not (ws / "series").is_dir():
        return []
    out: list[dict[str, Any]] = []
    for sdir in sorted(p for p in (ws / "series").iterdir() if p.is_dir()):
        smeta_path = sdir / "series.json"
        if not smeta_path.is_file():
            continue
        smeta = read_json(smeta_path)
        out.append(
            {
                "slug": str(smeta.get("slug") or sdir.name),
                "title": str(smeta.get("title") or sdir.name),
                "genre_pack": str(smeta.get("genre_pack") or "default"),
                "author": str(smeta.get("author") or ""),
            }
        )
    return out


def _workspace_settings(ws: Path | None) -> dict[str, Any]:
    """Read plotlint.json workspace manifest if present."""
    if ws is None:
        return {}
    manifest = ws / "plotlint.json"
    return read_json(manifest) if manifest.is_file() else {}


def _available_style_packs(ws: Path | None) -> list[str]:
    """List available prose style pack names across built-in and workspace dirs."""
    names: set[str] = set()
    if ctx.STYLE_PACKS_DIR.is_dir():
        names.update(p.stem for p in ctx.STYLE_PACKS_DIR.glob("*.json") if p.is_file())
    if ws is not None and (ws / "style-packs").is_dir():
        names.update(p.stem for p in (ws / "style-packs").glob("*.json") if p.is_file())
    return sorted(names)


def _clean_str_list(val: Any, field_name: str) -> list[str]:
    """Validate a JSON array of strings and strip blank entries."""
    if not isinstance(val, list):
        raise ValueError(f"'{field_name}' must be a list of strings.")
    cleaned: list[str] = []
    for idx, item in enumerate(val):
        if not isinstance(item, str):
            raise ValueError(f"'{field_name}[{idx}]' must be a string.")
        s = item.strip()
        if s:
            cleaned.append(s)
    return cleaned


def _normalize_beats(existing: Any, brief_in: dict[str, Any]) -> dict[str, Any]:
    """Merge and validate a Scene Beat Arc dict against VALID_TURN / VALID_DILEMMA."""
    base_beats: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    merged: dict[str, Any] = dict(base_beats)
    for key, val in brief_in.items():
        if key in ("turn", "dilemma") and isinstance(val, dict):
            sub = dict(base_beats.get(key) if isinstance(base_beats.get(key), dict) else {})
            sub.update(val)
            merged[key] = sub
        else:
            merged[key] = val

    turn_raw = merged.get("turn") if isinstance(merged.get("turn"), dict) else {}
    dilemma_raw = merged.get("dilemma") if isinstance(merged.get("dilemma"), dict) else {}
    turn_type = str(turn_raw.get("type") or "action")
    dilemma_type = str(dilemma_raw.get("type") or "hard-choice")
    if turn_type not in VALID_TURN:
        raise ValueError(f"turn.type '{turn_type}' must be one of {sorted(VALID_TURN)}")
    if dilemma_type not in VALID_DILEMMA:
        raise ValueError(f"dilemma.type '{dilemma_type}' must be one of {sorted(VALID_DILEMMA)}")

    return {
        "inciting": str(merged.get("inciting") or ""),
        "complication": str(merged.get("complication") or ""),
        "turn": {
            "type": turn_type,
            "what": str(turn_raw.get("what") or ""),
        },
        "dilemma": {
            "type": dilemma_type,
            "q": str(dilemma_raw.get("q") or ""),
        },
        "climax": str(merged.get("climax") or ""),
        "resolution": str(merged.get("resolution") or ""),
    }


def _decode_and_validate_cover(filename: str, data_base64: str) -> tuple[str, str, bytes]:
    """Validate filename and image magic bytes for PNG/JPEG/WEBP cover uploads."""
    if not isinstance(data_base64, str) or not data_base64.strip():
        raise ValueError("Request body must include non-empty 'data_base64'.")

    b64_payload = data_base64.strip()
    if b64_payload.startswith("data:"):
        match = re.match(r"^data:[^;]+;base64,(.+)$", b64_payload, re.DOTALL)
        if not match:
            raise ValueError("Invalid data URL encoding for cover image.")
        b64_payload = match.group(1)

    try:
        raw = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid base64 image payload: {exc}") from exc

    if not raw or len(raw) > MAX_COVER_BYTES:
        raise ValueError("Cover image size must be between 1 byte and 5 MB.")

    suffix = Path(filename).suffix.lower() if filename else ""
    if suffix and suffix not in COVER_MIME_BY_EXT:
        raise ValueError("Cover filename must end with .png, .jpg, .jpeg, or .webp.")

    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        detected_family, ext, mime = "png", "png", "image/png"
    elif raw.startswith(b"\xff\xd8\xff"):
        detected_family = "jpeg"
        ext = "jpeg" if suffix == ".jpeg" else "jpg"
        mime = "image/jpeg"
    elif len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        detected_family, ext, mime = "webp", "webp", "image/webp"
    else:
        raise ValueError("Unsupported image format. Only PNG, JPEG, and WEBP are allowed.")

    if suffix:
        ext_family = "jpeg" if suffix in {".jpg", ".jpeg"} else suffix.lstrip(".")
        if ext_family != detected_family:
            raise ValueError(f"File extension '{suffix}' does not match {detected_family.upper()} image bytes.")

    return ext, mime, raw


def _make_scrub_checker(scene_id: str):
    """Build a scrub_checker callback compatible with lock_scene()."""

    def _checker(wc_path: Path) -> dict[str, Any]:
        cfg = resolve_scrub_config(wc_path)
        raw = wc_path.read_text(encoding="utf-8")
        res = scrub_text(raw, cfg, path_label=wc_path.name, strip_yaml=True)
        res["errors"] = [
            {
                "code": h.get("rule", "SCRUB"),
                "scope": scene_id,
                "message": (
                    f"L{h.get('line', 0)} [{h.get('rule', 'SCRUB')}]: "
                    f"{h.get('fragment', '')} — {h.get('note', '')}"
                ),
            }
            for h in res.get("hits", [])
        ]
        return res

    return _checker


class PlotLintHTTPServer(ThreadingHTTPServer):
    """Threaded localhost HTTP server carrying resolved workspace/book context."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        workspace_root: Path | None,
        default_book_root: Path | None,
        base_dir: Path | None = None,
    ) -> None:
        self.workspace_root = workspace_root
        self.default_book_root = default_book_root
        self.base_dir = base_dir
        super().__init__(server_address, RequestHandlerClass)


class PlotLintHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static studio assets and PlotLint JSON APIs."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress noisy stderr access logs during tests and local sessions."""
        return

    def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: Any) -> None:
        clean = _json_sanitize(payload)
        encoded = (json.dumps(clean, indent=2, allow_nan=False) + "\n").encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", encoded)

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json(status, {"ok": False, "error": message})

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            raise ValueError("Missing Content-Length header.")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request body size out of bounds.")
        raw_bytes = self.rfile.read(length)
        if not raw_bytes:
            raise ValueError("Empty JSON request body.")
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON request body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object.")
        return data

    def _resolve_book(self, query: dict[str, list[str]]) -> Path:
        srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
        book_arg = _first_param(query, "book")
        if book_arg:
            return ctx.resolve_book(book_arg, workspace_root=srv.workspace_root)
        if srv.default_book_root is not None:
            return srv.default_book_root
        if srv.workspace_root is not None:
            books = ctx.list_books(srv.workspace_root)
            if books:
                return books[0]
        raise ctx.BookContextError("No book specified and no book found in workspace.")

    def _serve_static(self, path: str) -> bool:
        entry = STATIC_ROUTES.get(path)
        if entry is None:
            return False
        filename, content_type = entry
        file_path = (STATIC_DIR / filename).resolve()
        if file_path.parent != STATIC_DIR.resolve() or not file_path.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, f"Static asset '{filename}' not found.")
            return True
        self._send_bytes(HTTPStatus.OK, content_type, file_path.read_bytes())
        return True

    def _handle_request(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query, keep_blank_values=False)

        if method == "GET" and self._serve_static(path):
            return

        try:
            if method == "GET" and path == "/api/workspace":
                self._get_workspace()
            elif method == "POST" and path == "/api/workspace/init":
                self._post_workspace_init()
            elif method == "PUT" and path == "/api/workspace/settings":
                self._put_workspace_settings(query)
            elif method == "POST" and path == "/api/books":
                self._post_books()
            elif method == "GET" and path == "/api/book":
                self._get_book(query)
            elif method == "GET" and path == "/api/book/meta":
                self._get_book_meta(query)
            elif method == "PUT" and path == "/api/book/meta":
                self._put_book_meta(query)
            elif method == "GET" and path == "/api/book/cover":
                self._get_book_cover(query)
            elif method == "POST" and path == "/api/book/cover":
                self._post_book_cover(query)
            elif method == "GET" and path == "/api/plan/lint":
                self._get_plan_lint(query)
            elif method == "PUT" and path == "/api/plan/meta":
                self._put_plan_meta(query)
            elif method == "GET" and path == "/api/scene":
                self._get_scene(query)
            elif method == "PUT" and path == "/api/scene":
                self._put_scene(query)
            elif method == "POST" and path == "/api/scene":
                self._post_scene(query)
            elif method == "PUT" and path == "/api/scene/meta":
                self._put_scene_meta(query)
            elif method == "PUT" and path == "/api/plan/chapters":
                self._put_plan_chapters(query)
            elif method == "PUT" and path == "/api/plan/beats":
                self._put_beats(query)
            elif method == "GET" and path == "/api/canon":
                self._get_canon(query)
            elif method == "PUT" and path == "/api/canon":
                self._put_canon(query)
            elif method == "GET" and path == "/api/scrub/config":
                self._get_scrub_config(query)
            elif method == "PUT" and path == "/api/scrub/config":
                self._put_scrub_config(query)
            elif method == "POST" and path == "/api/scrub/approve":
                self._post_scrub_approve(query)
            elif method == "GET" and path == "/api/names/draw":
                self._get_names_draw(query)
            elif method == "GET" and path == "/api/names/check":
                self._get_names_check(query)
            elif method == "GET" and path == "/api/diagnostics":
                self._get_diagnostics(query)
            elif method == "POST" and path == "/api/lock":
                self._post_lock(query)
            elif method == "POST" and path == "/api/export":
                self._post_export(query)
            else:
                self._send_error_json(HTTPStatus.NOT_FOUND, f"Unknown endpoint: {method} {path}")
        except ctx.BookContextError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
        except FileNotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
        except ValueError as exc:
            msg = str(exc)
            status = HTTPStatus.NOT_FOUND if "not found" in msg.lower() else HTTPStatus.BAD_REQUEST
            self._send_error_json(status, msg)
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"Internal error: {exc}")

    def do_GET(self) -> None:
        self._handle_request("GET")

    def do_PUT(self) -> None:
        self._handle_request("PUT")

    def do_POST(self) -> None:
        self._handle_request("POST")

    # ------------------------------------------------------------------
    # API Handlers
    # ------------------------------------------------------------------

    def _workspace_payload(self) -> dict[str, Any]:
        srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
        ws = srv.workspace_root
        book_paths = ctx.list_books(ws) if ws is not None else []
        if not book_paths and srv.default_book_root is not None:
            book_paths = [srv.default_book_root]

        books = [_book_summary(bdir) for bdir in book_paths]
        packs = ctx.available_packs(ws)
        return {
            "ok": True,
            "workspace": str(ws) if ws is not None else "",
            "books": books,
            "series": _workspace_series(ws),
            "packs": packs,
            "settings": _workspace_settings(ws),
        }

    def _resolve_optional_book(self, query: dict[str, list[str]]) -> Path | None:
        book_arg = _first_param(query, "book")
        if book_arg:
            return self._resolve_book(query)
        try:
            return self._resolve_book(query)
        except ctx.BookContextError:
            return None

    def _resolve_workspace(self, query: dict[str, list[str]]) -> Path:
        srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
        if srv.workspace_root is not None:
            return srv.workspace_root
        book = self._resolve_optional_book(query)
        if book is not None:
            ws = ctx.find_workspace_root(book)
            if ws is not None:
                return ws
        raise ctx.BookContextError("No PlotLint workspace initialized.")

    def _get_workspace(self) -> None:
        self._send_json(HTTPStatus.OK, self._workspace_payload())

    def _post_workspace_init(self) -> None:
        srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
        body = self._read_json_body()
        author_name = str(body.get("author_name") or "").strip()
        series_title = str(body.get("series_title") or "").strip()
        genre_pack = str(body.get("genre_pack") or "cozy-mystery").strip() or "cozy-mystery"
        book_title = str(body.get("book_title") or "").strip()
        raw_dir = body.get("dir")

        if not author_name:
            raise ValueError("Request body must include non-empty 'author_name'.")
        if not series_title:
            raise ValueError("Request body must include non-empty 'series_title'.")

        if isinstance(raw_dir, str) and raw_dir.strip():
            target_dir = Path(raw_dir.strip()).expanduser().resolve()
        elif srv.workspace_root is not None:
            target_dir = srv.workspace_root
        elif srv.base_dir is not None:
            target_dir = srv.base_dir
        else:
            target_dir = Path.cwd().resolve()

        ctx.load_pack(genre_pack, target_dir if (target_dir / "genres").is_dir() else None)
        ws = scaffold.init_workspace(
            target_dir,
            author_name=author_name,
            series_title=series_title,
            genre_pack=genre_pack,
        )

        created_book: Path | None = None
        if book_title:
            series_slug = scaffold.slugify(series_title)
            created_book = scaffold.new_book(ws, series_slug, book_title, number=1)

        srv.workspace_root = ws
        books = ctx.list_books(ws)
        if created_book is not None:
            srv.default_book_root = created_book.resolve()
        elif books:
            srv.default_book_root = books[0]

        payload = self._workspace_payload()
        payload["book"] = _book_summary(created_book) if created_book is not None else None
        self._send_json(HTTPStatus.OK, payload)

    def _put_workspace_settings(self, query: dict[str, list[str]]) -> None:
        ws = self._resolve_workspace(query)
        body = self._read_json_body()
        manifest_path = ws / "plotlint.json"
        manifest = read_json(manifest_path) if manifest_path.is_file() else {"schema_version": 1}

        if "press_site_dir" in body:
            raw_press = body.get("press_site_dir")
            if raw_press is None or (isinstance(raw_press, str) and not raw_press.strip()):
                manifest.pop("press_site_dir", None)
            elif isinstance(raw_press, str):
                manifest["press_site_dir"] = raw_press.strip()
            else:
                raise ValueError("'press_site_dir' must be a string or null.")

        if "default_genre_pack" in body:
            gp = str(body.get("default_genre_pack") or "").strip()
            if not gp:
                raise ValueError("'default_genre_pack' cannot be empty.")
            ctx.load_pack(gp, ws)
            manifest["default_genre_pack"] = gp

        if "style_packs" in body:
            packs = _clean_str_list(body.get("style_packs"), "style_packs")
            for p in packs:
                ctx.load_style_pack(p, ws)
            manifest["style_packs"] = packs

        write_json(manifest_path, manifest)
        self._send_json(HTTPStatus.OK, {"ok": True, "settings": manifest})

    def _post_books(self) -> None:
        srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
        ws = srv.workspace_root
        if ws is None and srv.default_book_root is not None:
            ws = ctx.find_workspace_root(srv.default_book_root)
        if ws is None:
            raise ctx.BookContextError("No PlotLint workspace initialized.")

        body = self._read_json_body()
        series_slug = str(body.get("series_slug") or "").strip()
        title = str(body.get("title") or "").strip()
        if not series_slug:
            raise ValueError("Request body must include non-empty 'series_slug'.")
        if not title:
            raise ValueError("Request body must include non-empty 'title'.")

        raw_num = body.get("number")
        if raw_num is None or raw_num == "":
            existing_nums: list[int] = []
            broot = ws / "series" / series_slug / "books"
            if broot.is_dir():
                for bdir in broot.iterdir():
                    bj = bdir / "book.json"
                    if bj.is_file():
                        try:
                            existing_nums.append(int(read_json(bj).get("number") or 0))
                        except (TypeError, ValueError):
                            pass
            number = (max(existing_nums) + 1) if existing_nums else 1
        elif isinstance(raw_num, int) and not isinstance(raw_num, bool) and raw_num >= 1:
            number = raw_num
        elif isinstance(raw_num, str) and raw_num.isdigit() and int(raw_num) >= 1:
            number = int(raw_num)
        else:
            raise ValueError("'number' must be a positive integer.")

        bdir = scaffold.new_book(ws, series_slug, title, number=number)
        if srv.default_book_root is None:
            srv.default_book_root = bdir.resolve()

        books = [_book_summary(b) for b in ctx.list_books(ws)]
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "book": _book_summary(bdir),
                "books": books,
            },
        )

    def _get_book(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        context = ctx.load_context(book_dir)
        status = scaffold.book_status(book_dir)
        lint = lint_book(book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "workspace": str(context["workspace"]) if context.get("workspace") else None,
                "author_dir": str(context["author_dir"]) if context.get("author_dir") else None,
                "series_dir": str(context["series_dir"]) if context.get("series_dir") else None,
                "book_dir": str(book_dir),
                "author": context["author"],
                "series": context["series"],
                "book": context["book"],
                "pack": context["pack"],
                "status": status,
                "plan": context["plan"],
                "canon": context["canon"],
                "lint": lint,
            },
        )

    def _get_book_meta(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        book_path = book_dir / "book.json"
        book_meta = read_json(book_path) if book_path.is_file() else {}
        ws = ctx.find_workspace_root(book_dir)
        settings = _workspace_settings(ws)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "book": book_meta,
                "press_site_dir": settings.get("press_site_dir", ""),
                "has_cover": bool(book_meta.get("cover_path")),
            },
        )

    def _put_book_meta(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        body = self._read_json_body()
        book_path = book_dir / "book.json"
        book_meta = read_json(book_path) if book_path.is_file() else {"book_id": book_dir.name}

        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                raise ValueError("'title' cannot be empty.")
            book_meta["title"] = title
        if "subtitle" in body:
            book_meta["subtitle"] = str(body.get("subtitle") or "")
        if "blurb" in body:
            book_meta["blurb"] = str(body.get("blurb") or "")
        if "status" in body:
            status = str(body.get("status") or "").strip()
            if status not in VALID_BOOK_STATUSES:
                raise ValueError(f"'status' must be one of {sorted(VALID_BOOK_STATUSES)}.")
            book_meta["status"] = status
        if "number" in body:
            num = body.get("number")
            if not isinstance(num, int) or isinstance(num, bool) or num < 1:
                raise ValueError("'number' must be a positive integer.")
            book_meta["number"] = num
        if "store_links" in body:
            raw_links = body.get("store_links")
            if not isinstance(raw_links, dict):
                raise ValueError("'store_links' must be an object.")
            cleaned_links: dict[str, str] = {}
            for k, v in raw_links.items():
                ks = str(k).strip()
                vs = str(v or "").strip()
                if ks and vs:
                    cleaned_links[ks] = vs
            book_meta["store_links"] = cleaned_links

        write_json(book_path, book_meta)

        ws = ctx.find_workspace_root(book_dir)
        press_site_dir = _workspace_settings(ws).get("press_site_dir", "")
        if "press_site_dir" in body and ws is not None:
            manifest_path = ws / "plotlint.json"
            manifest = read_json(manifest_path) if manifest_path.is_file() else {"schema_version": 1}
            raw_press = body.get("press_site_dir")
            if raw_press is None or (isinstance(raw_press, str) and not raw_press.strip()):
                manifest.pop("press_site_dir", None)
                press_site_dir = ""
            elif isinstance(raw_press, str):
                manifest["press_site_dir"] = raw_press.strip()
                press_site_dir = raw_press.strip()
            else:
                raise ValueError("'press_site_dir' must be a string or null.")
            write_json(manifest_path, manifest)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "book": book_meta,
                "press_site_dir": press_site_dir,
            },
        )

    def _post_book_cover(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        body = self._read_json_body()
        filename = str(body.get("filename") or "cover.png").strip()
        data_base64 = body.get("data_base64")
        if not isinstance(data_base64, str):
            raise ValueError("Request body must include string 'data_base64'.")

        ext, mime, raw_bytes = _decode_and_validate_cover(filename, data_base64)
        assets_dir = book_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        for old_ext in ("png", "jpg", "jpeg", "webp"):
            old_path = assets_dir / f"cover.{old_ext}"
            if old_ext != ext and old_path.is_file():
                old_path.unlink()

        rel_path = f"assets/cover.{ext}"
        cover_file = book_dir / rel_path
        cover_file.write_bytes(raw_bytes)

        book_path = book_dir / "book.json"
        book_meta = read_json(book_path) if book_path.is_file() else {"book_id": book_dir.name}
        book_meta["cover_path"] = rel_path
        write_json(book_path, book_meta)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "cover_path": rel_path,
                "content_type": mime,
                "bytes": len(raw_bytes),
                "book": book_meta,
            },
        )

    def _get_book_cover(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        book_path = book_dir / "book.json"
        if not book_path.is_file():
            raise FileNotFoundError("book.json not found.")
        book_meta = read_json(book_path)
        raw_cover = book_meta.get("cover_path")
        if not isinstance(raw_cover, str) or not raw_cover.strip():
            raise FileNotFoundError("No cover_path configured for this book.")

        resolved_book = book_dir.resolve()
        cover_path = (resolved_book / raw_cover).resolve()
        if resolved_book not in cover_path.parents or not cover_path.is_file():
            raise FileNotFoundError("Cover image file not found.")

        mime = COVER_MIME_BY_EXT.get(cover_path.suffix.lower())
        if not mime:
            raise ValueError("Unsupported cover image extension.")
        self._send_bytes(HTTPStatus.OK, mime, cover_path.read_bytes())

    def _get_plan_lint(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        self._send_json(HTTPStatus.OK, lint_book(book_dir))

    def _put_plan_meta(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        plan_path = book_dir / "story-plan.json"
        if not plan_path.is_file():
            raise ctx.BookContextError(f"story-plan.json not found in {book_dir}")
        plan = read_json(plan_path)
        body = self._read_json_body()

        if "brief" in body:
            brief_in = body.get("brief")
            if not isinstance(brief_in, dict):
                raise ValueError("'brief' must be an object.")
            brief_obj = dict(plan.get("brief") or {})
            if "pov" in brief_in:
                brief_obj["pov"] = str(brief_in.get("pov") or "")
            if "premise_line" in brief_in:
                brief_obj["premise_line"] = str(brief_in.get("premise_line") or "")
            if "genre" in brief_in:
                g_in = brief_in.get("genre")
                if not isinstance(g_in, dict):
                    raise ValueError("'brief.genre' must be an object.")
                g_cur = dict(brief_obj.get("genre") or {})
                for k, v in g_in.items():
                    g_cur[str(k)] = str(v or "")
                brief_obj["genre"] = g_cur
            if "protagonist_goals" in brief_in:
                goals_in = brief_in.get("protagonist_goals")
                if not isinstance(goals_in, dict):
                    raise ValueError("'brief.protagonist_goals' must be an object.")
                goals_cur = dict(brief_obj.get("protagonist_goals") or {})
                for k, v in goals_in.items():
                    goals_cur[str(k)] = str(v or "")
                brief_obj["protagonist_goals"] = goals_cur
            if "core_stakes" in brief_in:
                stakes_in = brief_in.get("core_stakes")
                if not isinstance(stakes_in, dict):
                    raise ValueError("'brief.core_stakes' must be an object.")
                stakes_cur = dict(brief_obj.get("core_stakes") or {})
                if "external" in stakes_in:
                    stakes_cur["external"] = _clean_str_list(stakes_in["external"], "brief.core_stakes.external")
                if "internal" in stakes_in:
                    stakes_cur["internal"] = _clean_str_list(stakes_in["internal"], "brief.core_stakes.internal")
                brief_obj["core_stakes"] = stakes_cur
            plan["brief"] = brief_obj

        if "antagonist" in body:
            ant_in = body.get("antagonist")
            if not isinstance(ant_in, dict):
                raise ValueError("'antagonist' must be an object.")
            ant = dict(plan.get("antagonist") or {})
            for key in ("name", "token", "role"):
                if key in ant_in:
                    ant[key] = str(ant_in.get(key) or "").strip()
            if "on_page_by_scene" in ant_in:
                val = str(ant_in.get("on_page_by_scene") or "").strip()
                if val:
                    ant["on_page_by_scene"] = val
                else:
                    ant.pop("on_page_by_scene", None)
            if "on_page_by_pct" in ant_in:
                pct = ant_in.get("on_page_by_pct")
                if pct is None or pct == "":
                    ant.pop("on_page_by_pct", None)
                else:
                    pct_f = float(pct)
                    if not (0.0 <= pct_f <= 1.0):
                        raise ValueError("'antagonist.on_page_by_pct' must be between 0 and 1.")
                    ant["on_page_by_pct"] = pct_f
            plan["antagonist"] = ant

        if "deaths_offpage" in body:
            val = body.get("deaths_offpage")
            if not isinstance(val, bool):
                raise ValueError("'deaths_offpage' must be a boolean.")
            plan["deaths_offpage"] = val

        if "clock" in body:
            clk_in = body.get("clock")
            if not isinstance(clk_in, dict):
                raise ValueError("'clock' must be an object.")
            cleaned_clk: dict[str, Any] = {}
            for key in ("type", "intro_scene", "expires_scene", "anchor"):
                val = str(clk_in.get(key) or "").strip()
                if val:
                    cleaned_clk[key] = val
            if "soft_secondary" in clk_in and isinstance(clk_in.get("soft_secondary"), bool):
                cleaned_clk["soft_secondary"] = clk_in["soft_secondary"]
            plan["clock"] = cleaned_clk

        if "personal_stakes" in body:
            ps_in = body.get("personal_stakes")
            if not isinstance(ps_in, dict):
                raise ValueError("'personal_stakes' must be an object.")
            cleaned_ps: dict[str, Any] = {}
            for key, val in ps_in.items():
                k = str(key).strip()
                if not k:
                    continue
                if k == "cost_of_delay_intro_scene":
                    s = str(val or "").strip()
                    if s:
                        cleaned_ps[k] = s
                elif isinstance(val, list):
                    cleaned_ps[k] = _clean_str_list(val, f"personal_stakes.{k}")
                elif isinstance(val, str) and val.strip():
                    cleaned_ps[k] = val.strip()
            plan["personal_stakes"] = cleaned_ps

        if "clues" in body:
            clues_in = body.get("clues")
            if not isinstance(clues_in, list):
                raise ValueError("'clues' must be a list.")
            norm_clues: list[dict[str, Any]] = []
            for idx, item in enumerate(clues_in):
                if not isinstance(item, dict):
                    raise ValueError(f"clues[{idx}] must be an object.")
                cid = str(item.get("id") or "").strip()
                kind = str(item.get("kind") or "technical").strip()
                intro = str(item.get("intro_scene") or "").strip()
                pays = str(item.get("pays_scene") or "").strip()
                if not cid or not intro or not pays:
                    raise ValueError(f"clues[{idx}] must include non-empty id, intro_scene, and pays_scene.")
                entry: dict[str, Any] = {
                    "id": cid,
                    "kind": kind,
                    "intro_scene": intro,
                    "pays_scene": pays,
                    "anchor": str(item.get("anchor") or "").strip(),
                }
                if isinstance(item.get("delivery"), dict):
                    entry["delivery"] = {str(k): str(v) for k, v in item["delivery"].items()}
                norm_clues.append(entry)
            plan["clues"] = norm_clues

        if "genre_milestones" in body:
            milestones_in = body.get("genre_milestones")
            if not isinstance(milestones_in, list):
                raise ValueError("'genre_milestones' must be a list.")
            norm_milestones: list[dict[str, Any]] = []
            for idx, item in enumerate(milestones_in):
                if not isinstance(item, dict):
                    raise ValueError(f"genre_milestones[{idx}] must be an object.")
                mid = str(item.get("id") or "").strip()
                axis = str(item.get("axis") or "external").strip()
                if not mid:
                    raise ValueError(f"genre_milestones[{idx}].id must be non-empty.")
                if axis not in {"external", "internal"}:
                    raise ValueError(f"genre_milestones[{idx}].axis must be 'external' or 'internal'.")
                entry = {"id": mid, "axis": axis, "anchor": str(item.get("anchor") or "").strip()}
                if isinstance(item.get("scene_ids"), list) and item["scene_ids"]:
                    entry["scene_ids"] = _clean_str_list(item["scene_ids"], f"genre_milestones[{idx}].scene_ids")
                elif item.get("scene_id"):
                    entry["scene_id"] = str(item["scene_id"]).strip()
                for opt_k in ("who", "note"):
                    if item.get(opt_k):
                        entry[opt_k] = str(item[opt_k])
                norm_milestones.append(entry)
            plan["genre_milestones"] = norm_milestones

        write_json(plan_path, plan)
        lint = lint_book(book_dir)
        self._send_json(HTTPStatus.OK, {"ok": True, "plan": plan, "lint": lint})

    def _get_scene(self, query: dict[str, list[str]]) -> None:
        scene_id = _first_param(query, "id")
        if not scene_id:
            raise ValueError("Missing required query parameter 'id'.")
        book_dir = self._resolve_book(query)
        context = ctx.load_context(book_dir)
        plan = context["plan"]
        scene = next(
            (s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id") == scene_id),
            None,
        )
        if scene is None:
            raise ValueError(f"Scene '{scene_id}' not found in story-plan.json")

        md_map = scene_markdown_map(book_dir, folder="working-copy")
        md_path = md_map.get(scene_id)
        if md_path is not None and md_path.is_file():
            markdown = md_path.read_text(encoding="utf-8")
            filename = md_path.name
            cfg_anchor: Path = md_path
        else:
            markdown = ""
            slug = str(scene.get("slug") or scaffold.slugify(str(scene.get("title") or scene_id)))
            filename = f"{scene_id}-{slug}.md"
            cfg_anchor = book_dir

        cfg = resolve_scrub_config(cfg_anchor)
        scrub = scrub_text(markdown, cfg, path_label=filename, strip_yaml=True)
        brief = slice_scene(book_dir, scene_id)
        regression = run_regression(book_dir, folder="working-copy", scene_id=scene_id)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "scene": scene,
                "filename": filename,
                "markdown": markdown,
                "brief": brief,
                "scrub": scrub,
                "regression": regression,
            },
        )

    def _put_scene(self, query: dict[str, list[str]]) -> None:
        scene_id = _first_param(query, "id")
        if not scene_id:
            raise ValueError("Missing required query parameter 'id'.")
        body = self._read_json_body()
        markdown = body.get("markdown")
        if not isinstance(markdown, str):
            raise ValueError("Request body must include string field 'markdown'.")

        book_dir = self._resolve_book(query)
        plan_path = book_dir / "story-plan.json"
        if not plan_path.is_file():
            raise ctx.BookContextError(f"story-plan.json not found in {book_dir}")
        plan = read_json(plan_path)
        scene = next(
            (s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id") == scene_id),
            None,
        )
        if scene is None:
            raise ValueError(f"Scene '{scene_id}' not found in story-plan.json")

        wc_dir = book_dir / "working-copy"
        wc_dir.mkdir(parents=True, exist_ok=True)
        md_map = scene_markdown_map(book_dir, folder="working-copy")
        md_path = md_map.get(scene_id)
        if md_path is None:
            slug = str(scene.get("slug") or scaffold.slugify(str(scene.get("title") or scene_id)))
            md_path = wc_dir / f"{scene_id}-{slug}.md"

        md_path.write_text(markdown, encoding="utf-8")

        if scene.get("status") == "planned" and markdown.strip():
            scene["status"] = "drafted"
            write_json(plan_path, plan)

        cfg = resolve_scrub_config(md_path)
        scrub = scrub_text(markdown, cfg, path_label=md_path.name, strip_yaml=True)
        brief = slice_scene(book_dir, scene_id)
        regression = run_regression(book_dir, folder="working-copy", scene_id=scene_id)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "scene": scene,
                "filename": md_path.name,
                "scrub": scrub,
                "brief": brief,
                "regression": regression,
            },
        )

    def _post_scene(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        raw_title = body.get("title")
        if not isinstance(raw_title, str) or not raw_title.strip():
            raise ValueError("Request body must include non-empty string 'title'.")
        title = raw_title.strip()

        act = str(body.get("act") or "A1").strip() or "A1"
        raw_ch = body.get("chapter")
        chapter: int | None
        if raw_ch is None or raw_ch == "":
            chapter = None
        elif isinstance(raw_ch, int) and not isinstance(raw_ch, bool) and raw_ch >= 1:
            chapter = raw_ch
        elif isinstance(raw_ch, str) and raw_ch.isdigit() and int(raw_ch) >= 1:
            chapter = int(raw_ch)
        else:
            raise ValueError("'chapter' must be a positive integer or null.")

        pov = str(body.get("pov") or "").strip()
        location = str(body.get("location") or "").strip()
        day = str(body.get("day") or "Day 1").strip() or "Day 1"

        book_dir = self._resolve_book(query)
        scene = scaffold.new_scene(
            book_dir,
            title,
            act=act,
            chapter=chapter,
            pov=pov,
            location=location,
            day=day,
        )
        status = scaffold.book_status(book_dir)
        plan = read_json(book_dir / "story-plan.json")
        lint = lint_book(book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "scene": scene,
                "status": status,
                "plan": plan,
                "lint": lint,
            },
        )

    def _put_scene_meta(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        scene_id = _first_param(query, "id") or str(body.get("id") or "").strip()
        if not scene_id:
            raise ValueError("Request must include non-empty scene 'id'.")

        book_dir = self._resolve_book(query)
        plan_path = book_dir / "story-plan.json"
        if not plan_path.is_file():
            raise ctx.BookContextError(f"story-plan.json not found in {book_dir}")
        plan = read_json(plan_path)
        scene = next(
            (s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id") == scene_id),
            None,
        )
        if scene is None:
            raise ValueError(f"Scene '{scene_id}' not found in story-plan.json")

        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                raise ValueError("'title' cannot be empty.")
            scene["title"] = title
        if "act" in body:
            act = str(body.get("act") or "").strip()
            if not act:
                raise ValueError("'act' cannot be empty.")
            scene["act"] = act
        for str_key in ("pov", "location", "day", "time", "duration", "event"):
            if str_key in body:
                scene[str_key] = str(body.get(str_key) or "").strip()

        for shift_key in ("ext", "int"):
            if shift_key in body:
                pair = body.get(shift_key)
                if not isinstance(pair, list) or len(pair) != 2 or not all(v in VALID_SHIFTS for v in pair):
                    raise ValueError(f"'{shift_key}' must be a 2-element list of values in {sorted(VALID_SHIFTS)}.")
                scene[shift_key] = list(pair)

        for list_key in ("avatars", "mentioned_only", "clues_in", "clues_out", "rules"):
            if list_key in body:
                scene[list_key] = _clean_str_list(body.get(list_key), list_key)

        if "threads" in body:
            raw_threads = body.get("threads")
            if not isinstance(raw_threads, list):
                raise ValueError("'threads' must be a list.")
            norm_threads: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_threads):
                if isinstance(item, str):
                    k = item.strip()
                    if k:
                        norm_threads.append({"key": k, "beat": ""})
                elif isinstance(item, dict):
                    k = str(item.get("key") or item.get("thread") or "").strip()
                    if not k:
                        raise ValueError(f"threads[{idx}].key must be non-empty.")
                    entry: dict[str, Any] = {"key": k}
                    if item.get("rest"):
                        entry["rest"] = str(item["rest"]).strip()
                    elif "beat" in item:
                        entry["beat"] = str(item.get("beat") or "").strip()
                    else:
                        entry["beat"] = ""
                    norm_threads.append(entry)
                else:
                    raise ValueError(f"threads[{idx}] must be a string or object.")
            scene["threads"] = norm_threads

        if "beats" in body:
            beats_val = body.get("beats")
            if beats_val is None:
                scene["beats"] = None
            elif isinstance(beats_val, dict):
                scene["beats"] = _normalize_beats(scene.get("beats"), beats_val)
            else:
                raise ValueError("'beats' must be an object or null.")

        write_json(plan_path, plan)
        lint = lint_book(book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "scene": scene,
                "lint": lint,
            },
        )

    def _put_plan_chapters(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        chapters_in = body.get("chapters")
        if not isinstance(chapters_in, list) or not chapters_in:
            raise ValueError("'chapters' must be a non-empty list.")

        book_dir = self._resolve_book(query)
        plan_path = book_dir / "story-plan.json"
        if not plan_path.is_file():
            raise ctx.BookContextError(f"story-plan.json not found in {book_dir}")
        plan = read_json(plan_path)

        valid_scene_ids = {
            str(s["id"]) for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("id")
        }

        normalized: list[dict[str, Any]] = []
        for idx, ch in enumerate(chapters_in):
            if not isinstance(ch, dict):
                raise ValueError(f"chapters[{idx}] must be an object.")
            num = ch.get("number")
            if not isinstance(num, int) or isinstance(num, bool) or num < 1:
                raise ValueError(f"chapters[{idx}].number must be a positive integer.")
            raw_scenes = ch.get("scenes")
            if not isinstance(raw_scenes, list):
                raise ValueError(f"chapters[{idx}].scenes must be a list of scene IDs.")

            cleaned_scenes: list[str] = []
            for sid in raw_scenes:
                sid_str = str(sid).strip()
                if sid_str not in valid_scene_ids:
                    raise ValueError(f"Unknown scene ID '{sid_str}' in chapter {num}.")
                cleaned_scenes.append(sid_str)

            entry: dict[str, Any] = {
                "number": num,
                "title": str(ch.get("title") or f"Chapter {num}"),
                "scenes": cleaned_scenes,
            }
            waiver = ch.get("density_waiver")
            if isinstance(waiver, str) and waiver.strip():
                entry["density_waiver"] = waiver.strip()
            normalized.append(entry)

        plan["chapters"] = normalized
        write_json(plan_path, plan)
        lint = lint_book(book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "chapters": normalized,
                "lint": lint,
            },
        )

    def _put_beats(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        target = body.get("target")
        if target not in {"act", "scene"}:
            raise ValueError("'target' must be 'act' or 'scene'.")
        target_id = str(body.get("id") or "").strip()
        if not target_id:
            raise ValueError("Request body must include non-empty 'id'.")
        brief_in = body.get("beats")
        if not isinstance(brief_in, dict):
            raise ValueError("'beats' must be an object.")

        book_dir = self._resolve_book(query)
        plan_path = book_dir / "story-plan.json"
        if not plan_path.is_file():
            raise ctx.BookContextError(f"story-plan.json not found in {book_dir}")
        plan = read_json(plan_path)

        collection_key = "acts" if target == "act" else "scenes"
        target_obj = next(
            (
                item
                for item in (plan.get(collection_key) or [])
                if isinstance(item, dict) and item.get("id") == target_id
            ),
            None,
        )
        if target_obj is None:
            raise ValueError(f"{target.capitalize()} '{target_id}' not found in story-plan.json")

        normalized_beats = _normalize_beats(target_obj.get("beats"), brief_in)

        target_obj["beats"] = normalized_beats
        write_json(plan_path, plan)
        lint = lint_book(book_dir)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "target": target,
                "id": target_id,
                "beats": normalized_beats,
                "lint": lint,
            },
        )

    def _get_canon(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        canon_path = book_dir / "canon.json"
        canon = read_json(canon_path) if canon_path.is_file() else {}
        self._send_json(HTTPStatus.OK, {"ok": True, "canon": canon})

    def _put_canon(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        canon_path = book_dir / "canon.json"
        canon = read_json(canon_path) if canon_path.is_file() else {}
        body = self._read_json_body()

        if "approved_names" in body:
            an_in = body.get("approved_names")
            if not isinstance(an_in, dict):
                raise ValueError("'approved_names' must be an object.")
            an_cur = dict(canon.get("approved_names") or {})
            for key in ("cast", "places_brands", "whitelist"):
                if key in an_in:
                    an_cur[key] = _clean_str_list(an_in[key], f"approved_names.{key}")
            canon["approved_names"] = an_cur

        if "embargo" in body:
            emb_in = body.get("embargo")
            if not isinstance(emb_in, list):
                raise ValueError("'embargo' must be a list.")
            norm_emb: list[dict[str, str]] = []
            for idx, item in enumerate(emb_in):
                if not isinstance(item, dict):
                    raise ValueError(f"embargo[{idx}] must be an object.")
                term = str(item.get("term") or "").strip()
                rev = str(item.get("reveal_scene") or "").strip()
                secret = str(item.get("secret") or "").strip()
                if not term or not rev:
                    raise ValueError(f"embargo[{idx}] must include non-empty 'term' and 'reveal_scene'.")
                norm_emb.append({"secret": secret, "term": term, "reveal_scene": rev})
            canon["embargo"] = norm_emb

        if "required_beats" in body:
            rb_in = body.get("required_beats")
            if not isinstance(rb_in, dict):
                raise ValueError("'required_beats' must be an object.")
            norm_rb: dict[str, list[str]] = {}
            for sid, beats in rb_in.items():
                sid_s = str(sid).strip()
                if sid_s:
                    cleaned_beats = _clean_str_list(beats, f"required_beats.{sid_s}")
                    if cleaned_beats:
                        norm_rb[sid_s] = cleaned_beats
            canon["required_beats"] = norm_rb

        if "subplot_threads" in body:
            st_in = body.get("subplot_threads")
            if isinstance(st_in, dict):
                norm_st: dict[str, dict[str, Any]] = {}
                for idx, (k, v) in enumerate(st_in.items(), 1):
                    ks = str(k).strip()
                    if not ks:
                        continue
                    if isinstance(v, dict):
                        norm_st[ks] = {
                            "label": str(v.get("label") or ks).strip(),
                            "order": int(v.get("order") or idx),
                        }
                    else:
                        norm_st[ks] = {"label": str(v or ks).strip(), "order": idx}
                canon["subplot_threads"] = norm_st
            elif isinstance(st_in, list):
                norm_st = {}
                for idx, item in enumerate(st_in, 1):
                    if isinstance(item, dict) and item.get("key"):
                        ks = str(item["key"]).strip()
                        norm_st[ks] = {
                            "label": str(item.get("label") or ks).strip(),
                            "order": int(item.get("order") or idx),
                        }
                canon["subplot_threads"] = norm_st
            else:
                raise ValueError("'subplot_threads' must be an object or list.")

        if "character_tokens" in body:
            ct_in = body.get("character_tokens")
            if not isinstance(ct_in, dict):
                raise ValueError("'character_tokens' must be an object.")
            norm_ct: dict[str, list[str]] = {}
            for name, toks in ct_in.items():
                ns = str(name).strip()
                if ns:
                    norm_ct[ns] = _clean_str_list(toks, f"character_tokens.{ns}")
            canon["character_tokens"] = norm_ct

        write_json(canon_path, canon)
        lint = lint_book(book_dir)
        self._send_json(HTTPStatus.OK, {"ok": True, "canon": canon, "lint": lint})

    def _get_scrub_config(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        cfg_path = book_dir / "scrub-config.json"
        cfg = read_json(cfg_path) if cfg_path.is_file() else {}
        ws = ctx.find_workspace_root(book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "config": cfg,
                "available_style_packs": _available_style_packs(ws),
            },
        )

    def _put_scrub_config(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        cfg_path = book_dir / "scrub-config.json"
        cfg = read_json(cfg_path) if cfg_path.is_file() else {}
        body = self._read_json_body()
        ws = ctx.find_workspace_root(book_dir)

        if "style_packs" in body:
            packs = _clean_str_list(body.get("style_packs"), "style_packs")
            for name in packs:
                ctx.load_style_pack(name, ws)
            cfg["style_packs"] = packs

        if "approved_literals" in body:
            lits = body.get("approved_literals")
            if not isinstance(lits, list):
                raise ValueError("'approved_literals' must be a list.")
            norm_lits: list[Any] = []
            for idx, item in enumerate(lits):
                if isinstance(item, str) and item.strip():
                    norm_lits.append(item.strip())
                elif isinstance(item, dict):
                    norm_lits.append(dict(item))
                else:
                    raise ValueError(f"approved_literals[{idx}] must be a non-empty string or object.")
            cfg["approved_literals"] = norm_lits

        if "stop_ngram_names" in body:
            cfg["stop_ngram_names"] = [
                s.lower() for s in _clean_str_list(body.get("stop_ngram_names"), "stop_ngram_names")
            ]

        write_json(cfg_path, cfg)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "config": cfg,
                "available_style_packs": _available_style_packs(ws),
            },
        )

    def _post_scrub_approve(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        body = self._read_json_body()
        pattern = str(body.get("pattern") or "").strip()
        if not pattern:
            raise ValueError("Request body must include non-empty 'pattern'.")
        note = str(body.get("note") or "Approved in Studio").strip()
        date_str = str(body.get("date") or datetime.date.today().isoformat()).strip()
        scene_id = str(body.get("scene_id") or _first_param(query, "scene_id") or "").strip()

        cfg_path = book_dir / "scrub-config.json"
        cfg = read_json(cfg_path) if cfg_path.is_file() else {
            "style_packs": ["universal", "en-us", "plain-spoken"],
            "approved_literals": [],
            "stop_ngram_names": [],
        }
        approved = cfg.get("approved_literals")
        if not isinstance(approved, list):
            approved = []

        entry = {"pattern": pattern, "note": note, "date": date_str}
        already = any(
            (isinstance(it, str) and it == pattern)
            or (isinstance(it, dict) and it.get("pattern") == pattern)
            for it in approved
        )
        if not already:
            approved.append(entry)
        cfg["approved_literals"] = approved
        write_json(cfg_path, cfg)

        payload: dict[str, Any] = {
            "ok": True,
            "entry": entry,
            "approved_literals": approved,
            "config": cfg,
        }
        if scene_id:
            md_map = scene_markdown_map(book_dir, folder="working-copy")
            md_path = md_map.get(scene_id)
            if md_path is not None and md_path.is_file():
                resolved_cfg = resolve_scrub_config(md_path)
                markdown = md_path.read_text(encoding="utf-8")
                payload["scrub"] = scrub_text(markdown, resolved_cfg, path_label=md_path.name, strip_yaml=True)
        self._send_json(HTTPStatus.OK, payload)

    def _get_names_draw(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_optional_book(query)
        raw_count = _first_param(query, "count") or "6"
        try:
            count = int(raw_count)
        except ValueError as exc:
            raise ValueError("'count' must be an integer.") from exc
        if count < 1 or count > 50:
            raise ValueError("'count' must be between 1 and 50.")

        gender = _first_param(query, "gender")
        role = _first_param(query, "role")
        names = draw_names(count=count, gender=gender, role=role, book_root=book_dir)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "count": len(names),
                "names": names,
            },
        )

    def _get_names_check(self, query: dict[str, list[str]]) -> None:
        name = _first_param(query, "name")
        if not name:
            raise ValueError("Missing required query parameter 'name'.")
        book_dir = self._resolve_optional_book(query)
        res = check_name(name, book_root=book_dir)
        self._send_json(HTTPStatus.OK, res)

    def _get_diagnostics(self, query: dict[str, list[str]]) -> None:
        book_dir = self._resolve_book(query)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "regression": run_regression(book_dir),
                "timeline": check_timeline(book_dir),
                "bleed": check_bleed(book_dir),
                "heat": analyze_word_heat(book_dir),
                "ceilings": check_ceilings(book_dir),
                "object_sweep": object_sweep(book_dir),
                "promise_scan": promise_scan(book_dir),
            },
        )

    def _post_lock(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        scene_id = str(body.get("scene_id") or "").strip()
        if not scene_id:
            raise ValueError("Request body must include non-empty 'scene_id'.")
        force = bool(body.get("force", False))

        book_dir = self._resolve_book(query)
        result = lock_scene(
            book_dir,
            scene_id,
            force=force,
            scrub_checker=_make_scrub_checker(scene_id),
        )
        self._send_json(HTTPStatus.OK, result)

    def _post_export(self, query: dict[str, list[str]]) -> None:
        body = self._read_json_body()
        kind = str(body.get("kind") or "").strip().lower()
        if kind not in {"epub", "txt", "bundle", "docx", "press-sync"}:
            raise ValueError("'kind' must be one of 'epub', 'txt', 'bundle', 'docx', 'press-sync'.")

        book_dir = self._resolve_book(query)
        if kind == "epub":
            result = build_epub(book_dir)
        elif kind == "txt":
            result = build_txt(book_dir)
        elif kind == "docx":
            try:
                from ..publish.docx import build_docx  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("DOCX exporter is not available in this build.") from exc
            result = build_docx(book_dir)
        elif kind == "press-sync":
            try:
                from ..publish.bundle import sync_to_press  # type: ignore[attr-defined]
            except ImportError as exc:
                raise RuntimeError("PlotLint Press sync helper is not available in this build.") from exc
            srv: PlotLintHTTPServer = self.server  # type: ignore[assignment]
            raw_press = body.get("press_site_dir")
            press_site_dir = raw_press.strip() if isinstance(raw_press, str) and raw_press.strip() else None
            ws_or_book = srv.workspace_root or ctx.find_workspace_root(book_dir) or book_dir
            result = sync_to_press(ws_or_book, press_site_dir=press_site_dir)
        else:
            bundle_dir = book_dir / "exports" / "bundle"
            result = export_bundle(book_dir, out_dir=bundle_dir)
            result["path"] = result.get("bundle_path")

        result["kind"] = kind
        self._send_json(HTTPStatus.OK, result)


def create_server(
    target: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> tuple[ThreadingHTTPServer, Path | None]:
    """Create a localhost PlotLint studio server and resolve workspace or book root."""
    base = Path(target).resolve() if target is not None else Path.cwd().resolve()
    ws_root = ctx.find_workspace_root(base)
    book_root = ctx.find_book_root(base)
    resolved = ws_root or book_root

    srv = PlotLintHTTPServer(
        (host, port),
        PlotLintHandler,
        workspace_root=ws_root,
        default_book_root=book_root,
        base_dir=base,
    )
    return srv, resolved


def serve_ui(
    target: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    """Start the PlotLint Local Web Studio HTTP server and optionally launch a browser."""
    srv, resolved = create_server(target=target, host=host, port=port)
    bound_host, bound_port = srv.server_address[0], srv.server_address[1]
    url = f"http://{bound_host}:{bound_port}/"
    print(f"PlotLint Studio serving at {url} (target: {resolved or 'unresolved'})")
    if open_browser:
        timer = threading.Timer(0.25, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
