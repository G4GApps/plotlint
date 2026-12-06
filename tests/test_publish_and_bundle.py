"""Tests for plotlint.publish (assembly, EPUB 3, plain text, print PDF, and author bundle)."""

from __future__ import annotations

import builtins
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import jsonschema
import pytest

import plotlint.publish as publish
from plotlint.publish import (
    assemble_book,
    build_docx,
    build_epub,
    build_print_pdf,
    build_txt,
    export_bundle,
    print_pdf,
    sync_to_press,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_WS = ROOT / "tests" / "fixtures" / "brass-lantern"
FIXTURE_BOOK = FIXTURE_WS / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"
BUNDLE_SCHEMA = ROOT / "schemas" / "author-bundle.v1.schema.json"


def test_import_publish_does_not_require_print_extras():
    assert "reportlab" not in sys.modules
    assert "pyphen" not in sys.modules
    assert "pypdf" not in sys.modules


def test_assemble_book_brass_lantern():
    res = assemble_book(FIXTURE_BOOK)
    assert res["book_id"] == "01-the-brass-lantern"
    assert res["title"] == "The Brass Lantern"
    assert res["author"] == "Clara Vance"
    assert res["series"] == "Alder Bay Mysteries"
    assert res["number"] == 1
    assert res["chapter_count"] == 3
    assert res["scene_count"] == 6
    assert res["word_count"] > 0
    assert len(res["chapters"]) == 3

    for idx, ch in enumerate(res["chapters"], start=1):
        assert ch["number"] == idx
        assert len(ch["scenes"]) == 2
        assert "* * *" in ch["markdown"]
        assert ch["word_count"] > 0


def test_assemble_book_strips_comment_and_respects_source(tmp_path: Path):
    book_copy = tmp_path / "book"
    book_copy.mkdir()
    (book_copy / "book.json").write_text(
        json.dumps({"book_id": "test-book", "title": "Test Book", "number": 1}),
        encoding="utf-8",
    )
    (book_copy / "canon.json").write_text(
        json.dumps({"scope": {"scene_separator": "* * *"}}),
        encoding="utf-8",
    )
    (book_copy / "story-plan.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "book_id": "test-book",
                "title": "Test Book",
                "chapters": [{"number": 1, "title": "Opening", "scenes": ["S01"]}],
                "scenes": [{"id": "S01"}],
            }
        ),
        encoding="utf-8",
    )
    wc = book_copy / "working-copy"
    wc.mkdir()
    (wc / "S01-start.md").write_text(
        "<!-- S01: Opening Scene -->\n\n*Rain* tapped the \"glass\" window.\n",
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match="manuscript"):
        assemble_book(book_copy, source="manuscript")

    ms = book_copy / "manuscript"
    ms.mkdir()
    (ms / "S01-start.md").write_text(
        "<!-- S01: Polished -->\n\nPolished prose.\n",
        encoding="utf-8",
    )
    auto_res = assemble_book(book_copy, source="auto")
    assert auto_res["chapters"][0]["scenes"][0] == "Polished prose."

    wc_res = assemble_book(book_copy, source="working-copy")
    assert wc_res["chapters"][0]["scenes"][0] == '*Rain* tapped the "glass" window.'


def test_build_epub_brass_lantern(tmp_path: Path):
    out_epub = tmp_path / "out.epub"
    res = build_epub(FIXTURE_BOOK, out_path=out_epub)
    assert res["ok"] is True
    assert Path(res["path"]) == out_epub
    assert out_epub.is_file()
    assert res["chapters"] == 3
    assert res["words"] > 0
    assert res["bytes"] == out_epub.stat().st_size

    with zipfile.ZipFile(out_epub, "r") as zf:
        infos = zf.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"

        names = set(zf.namelist())
        for expected in (
            "META-INF/container.xml",
            "OEBPS/content.opf",
            "OEBPS/toc.ncx",
            "OEBPS/nav.xhtml",
            "OEBPS/title.xhtml",
            "OEBPS/copyright.xhtml",
            "OEBPS/about.xhtml",
            "OEBPS/styles.css",
            "OEBPS/ch01.xhtml",
            "OEBPS/ch02.xhtml",
            "OEBPS/ch03.xhtml",
        ):
            assert expected in names

        for name in names:
            if name.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                ET.fromstring(zf.read(name))

        for ch_name in ("OEBPS/ch01.xhtml", "OEBPS/ch02.xhtml", "OEBPS/ch03.xhtml"):
            ch_text = zf.read(ch_name).decode("utf-8")
            assert '<p class="scene-break">* * *</p>' in ch_text

        ch1_text = zf.read("OEBPS/ch01.xhtml").decode("utf-8")
        assert "“" in ch1_text and "”" in ch1_text


def test_build_txt_brass_lantern_and_verify(tmp_path: Path):
    out_txt = tmp_path / "out.txt"
    res = build_txt(FIXTURE_BOOK, out_path=out_txt)
    assert res["ok"] is True
    assert out_txt.is_file()
    assert res["chapters"] == 3
    assert res["words"] > 0

    content = out_txt.read_text(encoding="utf-8")
    assert "CHAPTER ONE" in content
    assert "CHAPTER TWO" in content
    assert "CHAPTER THREE" in content
    assert "*  *  *" in content
    assert "“" in content and "”" in content

    verify_match = build_txt(FIXTURE_BOOK, out_path=out_txt, verify=True)
    assert verify_match["ok"] is True
    assert verify_match["matches_existing"] is True

    out_txt.write_text("tampered content\n", encoding="utf-8")
    verify_mismatch = build_txt(FIXTURE_BOOK, out_path=out_txt, verify=True)
    assert verify_mismatch["ok"] is False
    assert verify_mismatch["matches_existing"] is False
    assert out_txt.read_text(encoding="utf-8") == "tampered content\n"


def test_build_txt_italics_and_chapter_words(tmp_path: Path):
    book_dir = tmp_path / "book"
    (book_dir / "working-copy").mkdir(parents=True)
    (book_dir / "book.json").write_text(
        json.dumps({"book_id": "italics-test", "title": "Italics Test", "number": 1}),
        encoding="utf-8",
    )
    (book_dir / "canon.json").write_text(
        json.dumps({"scope": {"scene_separator": "* * *"}}),
        encoding="utf-8",
    )
    (book_dir / "story-plan.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "book_id": "italics-test",
                "title": "Italics Test",
                "chapters": [{"number": 21, "title": "Twenty-First", "scenes": ["S01"]}],
                "scenes": [{"id": "S01"}],
            }
        ),
        encoding="utf-8",
    )
    (book_dir / "working-copy" / "S01-scene.md").write_text(
        'She whispered, *"Watch out"* and left.',
        encoding="utf-8",
    )
    out = tmp_path / "italics.txt"
    build_txt(book_dir, out_path=out)
    text = out.read_text(encoding="utf-8")
    assert "CHAPTER TWENTY-ONE" in text
    assert "_“Watch out”_" in text


def test_export_bundle_brass_lantern(tmp_path: Path):
    bundle_dir = tmp_path / "bundle"
    res = export_bundle(FIXTURE_WS, out_dir=bundle_dir, include_artifacts=True)
    assert res["ok"] is True
    assert res["books"] == 1

    bundle_json_path = bundle_dir / "bundle.json"
    assert bundle_json_path.is_file()
    bundle = json.loads(bundle_json_path.read_text(encoding="utf-8"))
    schema = json.loads(BUNDLE_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(instance=bundle, schema=schema)

    assert bundle["schema_version"] == "author-bundle/v1"
    assert bundle["author"]["slug"] == "clara-vance"
    assert len(bundle["series"]) == 1
    assert len(bundle["books"]) == 1

    book = bundle["books"][0]
    assert book["book_id"] == "01-the-brass-lantern"
    assert book["spoiler_guard"]["antagonist_name"] == "Julian Mercer"
    assert "forged mortgage" in book["spoiler_guard"]["forbidden_terms"]

    epubs = list((bundle_dir / "artifacts" / "01-the-brass-lantern").glob("*.epub"))
    txts = list((bundle_dir / "artifacts" / "01-the-brass-lantern").glob("*.txt"))
    assert len(epubs) == 1
    assert len(txts) == 1
    assert book["artifacts"]["epub_path"] == "artifacts/01-the-brass-lantern/01-the-brass-lantern.epub"
    assert book["artifacts"]["txt_path"] == "artifacts/01-the-brass-lantern/01-the-brass-lantern.txt"

    no_art_dir = tmp_path / "bundle-no-artifacts"
    res2 = export_bundle(FIXTURE_BOOK, out_dir=no_art_dir, include_artifacts=False)
    assert res2["ok"] is True
    assert not (no_art_dir / "artifacts").exists()
    bundle2 = json.loads((no_art_dir / "bundle.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=bundle2, schema=schema)
    assert bundle2["books"][0]["artifacts"]["epub_path"] is None
    assert bundle2["books"][0]["artifacts"]["txt_path"] is None


def test_build_epub_with_cover_and_without_pillow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from PIL import Image

    book_dir = tmp_path / "book"
    (book_dir / "working-copy").mkdir(parents=True)
    cover_path = book_dir / "cover.png"
    Image.new("RGB", (1800, 2700), color=(40, 80, 120)).save(cover_path, format="PNG")

    (book_dir / "book.json").write_text(
        json.dumps(
            {
                "book_id": "cover-book",
                "title": "Cover Book",
                "number": 1,
                "cover_path": "cover.png",
            }
        ),
        encoding="utf-8",
    )
    (book_dir / "canon.json").write_text(json.dumps({"scope": {"scene_separator": "* * *"}}), encoding="utf-8")
    (book_dir / "story-plan.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "book_id": "cover-book",
                "title": "Cover Book",
                "chapters": [{"number": 1, "title": "One", "scenes": ["S01"]}],
                "scenes": [{"id": "S01"}],
            }
        ),
        encoding="utf-8",
    )
    (book_dir / "working-copy" / "S01-open.md").write_text("A short opening.", encoding="utf-8")

    epub_pil = tmp_path / "with_pil.epub"
    build_epub(book_dir, out_path=epub_pil)
    with zipfile.ZipFile(epub_pil, "r") as zf:
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        assert 'properties="cover-image"' in opf
        assert '<meta name="cover" content="cover-image"/>' in opf
        assert "OEBPS/images/cover.png" in zf.namelist()
        assert "OEBPS/cover.xhtml" in zf.namelist()

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("No module named 'PIL'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    epub_nopil = tmp_path / "no_pil.epub"
    build_epub(book_dir, out_path=epub_nopil)
    with zipfile.ZipFile(epub_nopil, "r") as zf:
        assert zf.read("OEBPS/images/cover.png") == cover_path.read_bytes()


def test_print_pdf_font_discovery_and_optional_reportlab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fonts = print_pdf.find_serif_fonts()
    assert isinstance(fonts, dict)
    for key in ("regular", "italic", "bold", "bold_italic"):
        assert key in fonts
        assert fonts[key] is None or isinstance(fonts[key], str)

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "reportlab" or name.startswith("reportlab."):
            raise ImportError("No module named 'reportlab'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match=r"plotlint\[print\]"):
        build_print_pdf(FIXTURE_BOOK, out_path=tmp_path / "out.pdf")


def test_publish_all_exports():
    assert set(publish.__all__) == {
        "assemble_book",
        "build_docx",
        "build_epub",
        "build_txt",
        "build_print_pdf",
        "export_bundle",
        "sync_to_press",
    }


def test_build_docx_brass_lantern(tmp_path: Path):
    out_docx = tmp_path / "out.docx"
    res = build_docx(FIXTURE_BOOK, out_path=out_docx)
    assert res["ok"] is True
    assert Path(res["path"]) == out_docx
    assert out_docx.is_file()
    assert res["chapters"] == 3
    assert res["words"] > 0
    assert res["bytes"] == out_docx.stat().st_size

    with zipfile.ZipFile(out_docx, "r") as zf:
        names = set(zf.namelist())
        for required in (
            "[Content_Types].xml",
            "_rels/.rels",
            "word/_rels/document.xml.rels",
            "word/document.xml",
            "word/styles.xml",
            "docProps/core.xml",
            "docProps/app.xml",
        ):
            assert required in names

        for name in names:
            if name.endswith((".xml", ".rels")):
                ET.fromstring(zf.read(name))

        styles_xml = zf.read("word/styles.xml").decode("utf-8")
        assert "Times New Roman" in styles_xml
        assert 'w:line="480"' in styles_xml
        assert 'w:lineRule="auto"' in styles_xml
        assert 'w:sz w:val="24"' in styles_xml

        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert 'w:top="1440"' in doc_xml
        assert 'w:bottom="1440"' in doc_xml
        assert 'w:left="1440"' in doc_xml
        assert 'w:right="1440"' in doc_xml
        assert 'w:br w:type="page"' in doc_xml
        assert "CHAPTER ONE" in doc_xml
        assert "CHAPTER TWO" in doc_xml
        assert "CHAPTER THREE" in doc_xml
        assert "* * *" in doc_xml
        assert "“" in doc_xml and "”" in doc_xml


def test_build_docx_inline_runs_and_no_smart_quotes(tmp_path: Path):
    book_dir = tmp_path / "book"
    (book_dir / "working-copy").mkdir(parents=True)
    (book_dir / "book.json").write_text(
        json.dumps({"book_id": "docx-inline", "title": "Inline Test", "number": 1}),
        encoding="utf-8",
    )
    (book_dir / "canon.json").write_text(
        json.dumps({"scope": {"scene_separator": "* * *"}}),
        encoding="utf-8",
    )
    (book_dir / "story-plan.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "book_id": "docx-inline",
                "title": "Inline Test",
                "chapters": [{"number": 1, "title": "Opening", "scenes": ["S01", "S02"]}],
                "scenes": [{"id": "S01"}, {"id": "S02"}],
            }
        ),
        encoding="utf-8",
    )
    (book_dir / "working-copy" / "S01-first.md").write_text(
        'She said, *"Watch **this**"* carefully.',
        encoding="utf-8",
    )
    (book_dir / "working-copy" / "S02-second.md").write_text(
        'He replied, "Hold on."',
        encoding="utf-8",
    )

    out_smart = tmp_path / "smart.docx"
    build_docx(book_dir, out_path=out_smart, smart_quotes=True)
    with zipfile.ZipFile(out_smart, "r") as zf:
        doc_smart = zf.read("word/document.xml").decode("utf-8")
        assert "<w:i" in doc_smart
        assert "<w:b" in doc_smart
        assert "* * *" in doc_smart
        assert "“Watch " in doc_smart

    out_plain = tmp_path / "plain.docx"
    build_docx(book_dir, out_path=out_plain, smart_quotes=False)
    with zipfile.ZipFile(out_plain, "r") as zf:
        doc_plain = zf.read("word/document.xml").decode("utf-8")
        assert "“" not in doc_plain
        assert '"Hold on."' in doc_plain


def test_sync_to_press_with_config_and_mock_cli(tmp_path: Path):
    ws_copy = tmp_path / "ws"
    shutil.copytree(FIXTURE_WS, ws_copy)
    site_dir = tmp_path / "press-site"
    site_dir.mkdir()

    manifest_path = ws_copy / "plotlint.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["press_site_dir"] = str(site_dir)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    log_file = tmp_path / "press-calls.log"
    mock_bin = tmp_path / "mock-press.py"
    mock_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        f"log_path = Path({str(log_file)!r})\n"
        "cmd = sys.argv[1]\n"
        "prev = log_path.read_text() if log_path.exists() else ''\n"
        "log_path.write_text(prev + ' '.join(sys.argv[1:]) + '\\n')\n"
        "if cmd == 'import':\n"
        "    bdir = Path(sys.argv[2])\n"
        "    assert (bdir / 'bundle.json').is_file()\n"
        "    data = json.loads((bdir / 'bundle.json').read_text())\n"
        "    assert len(data['books']) == 1\n"
        "    print('Imported 1 book')\n"
        "elif cmd == 'check':\n"
        "    print('PASS — checked 1 file(s), 0 error(s)')\n"
        "else:\n"
        "    sys.exit(2)\n",
        encoding="utf-8",
    )
    mock_bin.chmod(0o755)

    res = sync_to_press(ws_copy, press_bin=mock_bin)
    assert res["ok"] is True
    assert res["books"] == 1
    assert Path(res["press_site_dir"]) == site_dir.resolve()
    assert "Imported 1 book" in res["import_output"]
    assert "PASS" in res["check_output"]

    calls = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(calls) == 2
    assert calls[0].startswith("import ")
    assert f"--site-dir {site_dir.resolve()}" in calls[0]
    assert calls[1] == f"check --site-dir {site_dir.resolve()}"
    exported_tmp_dir = Path(calls[0].split()[1])
    assert not exported_tmp_dir.exists()


def test_sync_to_press_real_cli_if_present(tmp_path: Path):
    press_mjs = ROOT.parent / "plotlint-press" / "bin" / "plotlint-press.mjs"
    if not press_mjs.is_file() or shutil.which("node") is None:
        pytest.skip("plotlint-press CLI or node not available")

    site_dir = tmp_path / "real-press-site"
    init_proc = subprocess.run(
        ["node", str(press_mjs), "init", str(site_dir), "--author", "Clara Vance", "--site-url", "https://claravance.example"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert init_proc.returncode == 0, init_proc.stderr

    res = sync_to_press(FIXTURE_WS, press_site_dir=site_dir)
    assert res["ok"] is True, res
    assert res["books"] == 1
    assert "Clara Vance" in res["import_output"]
    assert "PASS" in res["check_output"]

    catalog_data = json.loads((site_dir / "content" / "catalog.json").read_text(encoding="utf-8"))
    book0_artifacts = catalog_data["books"][0]["artifacts"]
    assert book0_artifacts.get("sample_title")
    assert isinstance(book0_artifacts.get("sample_excerpt"), list)
    assert len(book0_artifacts["sample_excerpt"]) >= 1
