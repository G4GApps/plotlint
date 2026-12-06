"""Tests for PlotLint Local Web Studio HTTP server, JSON APIs, and static assets."""

from __future__ import annotations

import base64
import json
import shutil
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from plotlint.ui import create_server

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"


def _copy_ws(tmp_path: Path) -> tuple[Path, Path]:
    ws = tmp_path / "ws"
    shutil.copytree(FIXTURE, ws)
    book = ws / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"
    return ws, book


def _request(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
) -> tuple[int, bytes, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type", "")


def _request_json(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
) -> tuple[int, dict]:
    status, raw, _ = _request(base_url, path, method=method, payload=payload)
    return status, json.loads(raw.decode("utf-8"))


def test_ui_server_static_and_api_roundtrip(tmp_path: Path):
    ws, book = _copy_ws(tmp_path)
    srv, resolved = create_server(ws, host="127.0.0.1", port=0)
    assert resolved == ws.resolve()

    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Static assets
        status, html_bytes, ctype = _request(base_url, "/")
        assert status == 200
        assert "text/html" in ctype
        assert b"PlotLint Studio" in html_bytes
        assert b"Book Setup &amp; Canon" in html_bytes
        assert b"onboarding-wizard" in html_bytes

        status, css_bytes, ctype = _request(base_url, "/app.css")
        assert status == 200
        assert "text/css" in ctype
        assert b"--bg-paper" in css_bytes

        status, js_bytes, ctype = _request(base_url, "/app.js")
        assert status == 200
        assert "javascript" in ctype
        assert b"/api/workspace" in js_bytes

        # 2. Workspace listing
        status, ws_json = _request_json(base_url, "/api/workspace")
        assert status == 200
        assert ws_json["ok"] is True
        assert any(b["book_id"] == "01-the-brass-lantern" for b in ws_json["books"])
        assert "cozy-mystery" in ws_json["packs"]

        # 3. Book, Lint, Scene, Diagnostics
        status, book_json = _request_json(base_url, "/api/book")
        assert status == 200
        assert book_json["ok"] is True
        assert book_json["status"]["total_scenes"] == 6
        assert book_json["lint"]["ok"] is True

        status, lint_json = _request_json(base_url, "/api/plan/lint")
        assert status == 200
        assert lint_json["ok"] is True

        status, s01_json = _request_json(base_url, "/api/scene?id=S01")
        assert status == 200
        assert s01_json["ok"] is True
        assert s01_json["scene"]["id"] == "S01"
        assert "H-19" in s01_json["markdown"]
        original_s01_md = s01_json["markdown"]

        status, diag_json = _request_json(base_url, "/api/diagnostics")
        assert status == 200
        assert diag_json["ok"] is True
        assert diag_json["regression"]["ok"] is True
        assert diag_json["timeline"]["ok"] is True
        assert "ceilings" in diag_json and "heat" in diag_json

        # 4. PUT /api/scene with kill-list violation, then clean prose
        dirty_md = original_s01_md + "\nA shiver ran down her spine.\n"
        status, put_dirty = _request_json(
            base_url,
            "/api/scene?id=S01",
            method="PUT",
            payload={"markdown": dirty_md},
        )
        assert status == 200
        assert put_dirty["ok"] is True
        assert put_dirty["scrub"]["ok"] is False
        assert any(h["rule"] == "KILL-LIST" for h in put_dirty["scrub"]["hits"])

        # Lock should block when S01 has a scrub hit
        status, blocked_lock = _request_json(
            base_url,
            "/api/lock",
            method="POST",
            payload={"scene_id": "S01"},
        )
        assert status == 200
        assert blocked_lock["ok"] is False
        assert blocked_lock["locked"] is False

        status, put_clean = _request_json(
            base_url,
            "/api/scene?id=S01",
            method="PUT",
            payload={"markdown": original_s01_md},
        )
        assert status == 200
        assert put_clean["ok"] is True
        assert put_clean["scrub"]["ok"] is True

        # Lock should now succeed
        status, ok_lock = _request_json(
            base_url,
            "/api/lock",
            method="POST",
            payload={"scene_id": "S01"},
        )
        assert status == 200
        assert ok_lock["ok"] is True
        assert ok_lock["locked"] is True
        assert (book / "manuscript" / "S01-morning-alarm.md").is_file()

        # 5. PUT /api/plan/chapters moving S02 to chapter 2
        updated_chapters = [
            {"number": 1, "title": "The Drop Box", "scenes": ["S01"]},
            {"number": 2, "title": "Old Bonds", "scenes": ["S02", "S03", "S04"]},
            {"number": 3, "title": "The Six O'Clock Vote", "scenes": ["S05", "S06"]},
        ]
        status, ch_res = _request_json(
            base_url,
            "/api/plan/chapters",
            method="PUT",
            payload={"chapters": updated_chapters},
        )
        assert status == 200
        assert ch_res["ok"] is True
        assert "lint" in ch_res
        persisted_plan = json.loads((book / "story-plan.json").read_text(encoding="utf-8"))
        assert persisted_plan["chapters"][0]["scenes"] == ["S01"]
        assert persisted_plan["chapters"][1]["scenes"] == ["S02", "S03", "S04"]

        # 6. PUT /api/plan/beats updating Act A1 climax
        new_climax = "Nora logs H-19 and secures the harbor manifest before sunrise."
        status, beats_res = _request_json(
            base_url,
            "/api/plan/beats",
            method="PUT",
            payload={
                "target": "act",
                "id": "A1",
                "beats": {"climax": new_climax},
            },
        )
        assert status == 200
        assert beats_res["ok"] is True
        assert beats_res["lint"]["ok"] is True
        persisted_plan = json.loads((book / "story-plan.json").read_text(encoding="utf-8"))
        assert persisted_plan["acts"][0]["beats"]["climax"] == new_climax

        # 7. POST /api/scene creates planned S07, then PUT /api/scene marks it drafted
        status, created_scene = _request_json(
            base_url,
            "/api/scene",
            method="POST",
            payload={"title": "Harbor Epilogue", "act": "A3", "chapter": 3, "pov": "Nora Hale"},
        )
        assert status == 200
        assert created_scene["ok"] is True
        assert created_scene["scene"]["id"] == "S07"
        assert created_scene["scene"]["status"] == "planned"

        status, drafted_s07 = _request_json(
            base_url,
            "/api/scene?id=S07",
            method="PUT",
            payload={"markdown": "Nora hung the brass lantern on the library hook.\n"},
        )
        assert status == 200
        assert drafted_s07["scene"]["status"] == "drafted"

        # 8. POST /api/export for epub, txt, and bundle
        for kind in ("epub", "txt", "bundle"):
            status, exp_res = _request_json(
                base_url,
                "/api/export",
                method="POST",
                payload={"kind": kind},
            )
            assert status == 200
            assert exp_res["ok"] is True
            out_path = Path(exp_res["path"])
            assert out_path.is_file()
            assert (book / "exports") in out_path.parents

        # 9. Clean JSON error handling on bad inputs
        status, err_scene = _request_json(base_url, "/api/scene?id=S99")
        assert status == 404
        assert "error" in err_scene

        status, err_export = _request_json(
            base_url,
            "/api/export",
            method="POST",
            payload={"kind": "invalid"},
        )
        assert status == 400
        assert "error" in err_export
    finally:
        srv.shutdown()
        srv.server_close()


def test_ui_onboarding_and_new_book(tmp_path: Path):
    fresh_dir = tmp_path / "fresh-studio"
    fresh_dir.mkdir()
    srv, resolved = create_server(fresh_dir, host="127.0.0.1", port=0)
    assert resolved is None

    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        status, ws_empty = _request_json(base_url, "/api/workspace")
        assert status == 200
        assert ws_empty["ok"] is True
        assert ws_empty["books"] == []
        assert "cozy-mystery" in ws_empty["packs"]

        # Initialize workspace + first book via POST /api/workspace/init
        status, init_res = _request_json(
            base_url,
            "/api/workspace/init",
            method="POST",
            payload={
                "author_name": "Clara Vance",
                "series_title": "Cedar Point Mysteries",
                "genre_pack": "cozy-mystery",
                "book_title": "The Copper Key",
            },
        )
        assert status == 200
        assert init_res["ok"] is True
        assert init_res["book"]["book_id"] == "01-the-copper-key"
        assert len(init_res["books"]) == 1
        assert (fresh_dir / "plotlint.json").is_file()

        # Create Book 2 via POST /api/books (auto-number = 2)
        status, b2_res = _request_json(
            base_url,
            "/api/books",
            method="POST",
            payload={
                "series_slug": "cedar-point-mysteries",
                "title": "The Silver Bell",
            },
        )
        assert status == 200
        assert b2_res["ok"] is True
        assert b2_res["book"]["book_id"] == "02-the-silver-bell"
        assert b2_res["book"]["number"] == 2
        assert len(b2_res["books"]) == 2
    finally:
        srv.shutdown()
        srv.server_close()


def test_ui_authoring_endpoints_roundtrip(tmp_path: Path, monkeypatch):
    ws, book = _copy_ws(tmp_path)
    srv, _ = create_server(ws, host="127.0.0.1", port=0)

    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. PUT /api/plan/meta
        plan_orig = json.loads((book / "story-plan.json").read_text(encoding="utf-8"))
        new_idea = "Truth survives when neighbors stand together in daylight."
        updated_clues = list(plan_orig["clues"]) + [
            {
                "id": "CL-STAMP",
                "kind": "setup",
                "intro_scene": "S01",
                "pays_scene": "S06",
                "anchor": "Wax council stamp impression.",
            }
        ]
        status, gm_res = _request_json(
            base_url,
            "/api/plan/meta",
            method="PUT",
            payload={
                "brief": {"premise_line": new_idea},
                "antagonist": dict(plan_orig["antagonist"], role="culprit"),
                "clock": dict(plan_orig["clock"], anchor="Council gavel drops Thursday at 6 PM."),
                "personal_stakes": dict(plan_orig["personal_stakes"]),
                "clues": updated_clues,
                "genre_milestones": list(plan_orig["genre_milestones"]),
            },
        )
        assert status == 200
        assert gm_res["ok"] is True
        assert gm_res["lint"]["ok"] is True
        assert gm_res["plan"]["brief"]["premise_line"] == new_idea
        assert any(c["id"] == "CL-STAMP" for c in gm_res["plan"]["clues"])

        # 2. PUT /api/scene/meta
        status, sm_res = _request_json(
            base_url,
            "/api/scene/meta",
            method="PUT",
            payload={
                "id": "S01",
                "title": "The Drop Box Lantern Updated",
                "act": "A1",
                "pov": "Nora Hale",
                "location": "Alder Bay Library Desk",
                "day": "Day 1",
                "time": "07:45",
                "ext": ["+", "-"],
                "int": ["+", "-"],
                "avatars": ["Nora Hale", "Miles Grant"],
                "mentioned_only": ["Arthur Hollis"],
                "clues_in": [],
                "clues_out": ["CL-LANTERN"],
                "threads": [
                    {"key": "case", "beat": "Log H-19 serial."},
                    {"key": "town", "beat": "Confirm Thursday vote."},
                ],
                "beats": {"climax": "Nora records H-19 in her notebook."},
            },
        )
        assert status == 200
        assert sm_res["ok"] is True
        assert sm_res["scene"]["location"] == "Alder Bay Library Desk"
        assert sm_res["lint"]["ok"] is True

        # 3. GET/PUT /api/book/meta + PUT /api/workspace/settings
        status, bm_get = _request_json(base_url, "/api/book/meta")
        assert status == 200
        assert bm_get["book"]["title"] == "The Brass Lantern"

        press_dir = tmp_path / "press-site"
        press_dir.mkdir()
        status, bm_put = _request_json(
            base_url,
            "/api/book/meta",
            method="PUT",
            payload={
                "title": "The Brass Lantern",
                "subtitle": "Alder Bay Mysteries, Book One",
                "status": "ready",
                "blurb": "Updated blurb for readers.",
                "store_links": {"kobo": "https://example.invalid/kobo"},
                "press_site_dir": str(press_dir),
            },
        )
        assert status == 200
        assert bm_put["book"]["subtitle"] == "Alder Bay Mysteries, Book One"
        assert bm_put["book"]["store_links"]["kobo"] == "https://example.invalid/kobo"
        assert bm_put["press_site_dir"] == str(press_dir)

        status, ws_set = _request_json(
            base_url,
            "/api/workspace/settings",
            method="PUT",
            payload={"press_site_dir": str(press_dir)},
        )
        assert status == 200
        assert ws_set["settings"]["press_site_dir"] == str(press_dir)

        # 4. Cover upload & fetch (valid PNG + invalid bytes rejected)
        # Minimal 1x1 transparent PNG
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
        )
        status, cov_post = _request_json(
            base_url,
            "/api/book/cover",
            method="POST",
            payload={
                "filename": "cover.png",
                "data_base64": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii"),
            },
        )
        assert status == 200
        assert cov_post["ok"] is True
        assert cov_post["cover_path"] == "assets/cover.png"
        assert (book / "assets" / "cover.png").read_bytes() == png_bytes

        status, cov_raw, cov_ctype = _request(base_url, "/api/book/cover")
        assert status == 200
        assert cov_ctype == "image/png"
        assert cov_raw == png_bytes

        status, bad_cov = _request_json(
            base_url,
            "/api/book/cover",
            method="POST",
            payload={
                "filename": "cover.png",
                "data_base64": base64.b64encode(b"not-an-image").decode("ascii"),
            },
        )
        assert status == 400
        assert "error" in bad_cov

        # 5. GET/PUT /api/canon
        status, canon_get = _request_json(base_url, "/api/canon")
        assert status == 200
        canon_orig = canon_get["canon"]
        cast_updated = list(canon_orig["approved_names"]["cast"]) + ["Clara Vance"]
        status, canon_put = _request_json(
            base_url,
            "/api/canon",
            method="PUT",
            payload={
                "approved_names": {
                    **canon_orig["approved_names"],
                    "cast": cast_updated,
                },
                "character_tokens": {
                    **canon_orig["character_tokens"],
                    "Clara Vance": ["Clara"],
                },
                "embargo": canon_orig["embargo"],
                "required_beats": canon_orig["required_beats"],
                "subplot_threads": canon_orig["subplot_threads"],
            },
        )
        assert status == 200
        assert "Clara Vance" in canon_put["canon"]["approved_names"]["cast"]

        # 6. GET/PUT /api/scrub/config + POST /api/scrub/approve
        status, sc_get = _request_json(base_url, "/api/scrub/config")
        assert status == 200
        assert "universal" in sc_get["available_style_packs"]

        status, sc_put = _request_json(
            base_url,
            "/api/scrub/config",
            method="PUT",
            payload={
                "style_packs": ["universal", "en-us", "plain-spoken"],
                "stop_ngram_names": list(sc_get["config"]["stop_ngram_names"]) + ["clara"],
            },
        )
        assert status == 200
        assert "clara" in sc_put["config"]["stop_ngram_names"]

        # Inject a STYLE-RULING watch item and verify POST /api/scrub/approve clears it
        cfg_file = book / "scrub-config.json"
        cfg_disk = json.loads(cfg_file.read_text(encoding="utf-8"))
        cfg_disk["ruling_watch"] = [{"pattern": r"\bharbor foghorn\b", "note": "watch motif"}]
        cfg_file.write_text(json.dumps(cfg_disk, indent=2), encoding="utf-8")

        s01_file = book / "working-copy" / "S01-morning-alarm.md"
        orig_s01 = s01_file.read_text(encoding="utf-8")
        s01_file.write_text(orig_s01 + "\nThe harbor foghorn sounded twice.\n", encoding="utf-8")

        status, s01_with_ruling = _request_json(base_url, "/api/scene?id=S01")
        assert status == 200
        assert any(h["rule"] == "STYLE-RULING" for h in s01_with_ruling["scrub"]["hits"])

        status, approve_res = _request_json(
            base_url,
            "/api/scrub/approve",
            method="POST",
            payload={
                "pattern": "harbor foghorn",
                "note": "Intentional harbor motif",
                "scene_id": "S01",
            },
        )
        assert status == 200
        assert approve_res["ok"] is True
        assert not any(h["rule"] == "STYLE-RULING" for h in approve_res["scrub"]["hits"])

        # 7. GET /api/names/draw and GET /api/names/check
        status, draw_res = _request_json(base_url, "/api/names/draw?count=4&gender=f")
        assert status == 200
        assert draw_res["ok"] is True
        assert len(draw_res["names"]) == 4

        status, chk_bad = _request_json(base_url, "/api/names/check?name=Nora+Hale")
        assert status == 200
        assert chk_bad["ok"] is False
        assert len(chk_bad["collisions"]) >= 1

        status, chk_ok = _request_json(base_url, "/api/names/check?name=Zelda+Merriweather")
        assert status == 200
        assert chk_ok["ok"] is True

        # 8. POST /api/export kind=docx and kind=press-sync
        status, docx_res = _request_json(
            base_url,
            "/api/export",
            method="POST",
            payload={"kind": "docx"},
        )
        assert status == 200
        assert docx_res["ok"] is True
        docx_path = Path(docx_res["path"])
        assert docx_path.is_file()
        with zipfile.ZipFile(docx_path) as zf:
            assert "word/document.xml" in zf.namelist()

        import plotlint.publish.bundle as bundle_mod

        monkeypatch.setattr(
            bundle_mod,
            "sync_to_press",
            lambda ws_or_book, press_site_dir=None: {
                "ok": True,
                "press_site_dir": str(press_site_dir or press_dir),
                "books": 1,
                "import_output": "Imported 1 book",
                "check_output": "Check passed",
            },
        )
        status, press_res = _request_json(
            base_url,
            "/api/export",
            method="POST",
            payload={"kind": "press-sync"},
        )
        assert status == 200
        assert press_res["ok"] is True
        assert press_res["kind"] == "press-sync"
        assert press_res["books"] == 1
    finally:
        srv.shutdown()
        srv.server_close()
