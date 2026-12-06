"""Unit tests for plotlint.context and plotlint.scaffold."""

from __future__ import annotations

import json
from pathlib import Path

from plotlint import context as ctx
from plotlint import scaffold

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brass-lantern"
FIXTURE_BOOK = FIXTURE / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern"


def test_context_resolves_fixture_hierarchy():
    c = ctx.load_context(FIXTURE_BOOK)
    assert c["workspace"] == FIXTURE.resolve()
    assert c["author"]["slug"] == "clara-vance"
    assert c["series"]["slug"] == "alder-bay-mysteries"
    assert c["pack"]["slug"] == "cozy-mystery"
    assert c["plan"]["schema_version"] == 2
    assert len(ctx.list_books(FIXTURE)) == 1
    chain = ctx.rule_chain(FIXTURE_BOOK)
    assert [p.name for p in chain] == ["universe-scrub.json", "series-scrub.json"]
    threads = ctx.book_threads(FIXTURE_BOOK)
    assert [t["key"] for t in threads] == ["case", "town", "personal"]


def test_scaffold_end_to_end(tmp_path: Path):
    ws = scaffold.init_workspace(
        tmp_path / "studio",
        author_name="Elena Marsh",
        series_title="Cedar Point Cases",
        genre_pack="ya-mystery",
    )
    assert (ws / "plotlint.json").is_file()
    assert (ws / "authors" / "elena-marsh" / "author.json").is_file()
    assert (ws / "series" / "cedar-point-cases" / "series.json").is_file()

    book = scaffold.new_book(ws, "cedar-point-cases", "The Locker Key", number=1)
    assert (book / "story-plan.json").is_file()
    assert (book / "canon.json").is_file()
    assert (book / "scrub-config.json").is_file()

    series_plan = json.loads((ws / "series" / "cedar-point-cases" / "series-plan.json").read_text(encoding="utf-8"))
    assert series_plan["$schema"] == "https://plotlint.com/schemas/series-plan.v1.schema.json"

    plan = json.loads((book / "story-plan.json").read_text(encoding="utf-8"))
    assert plan["$schema"] == "https://plotlint.com/schemas/story-plan.v2.schema.json"
    assert plan["schema_version"] == 2
    assert len(plan["acts"]) == 3

    scene = scaffold.new_scene(book, "Morning Locker Check", act="A1", chapter=1, pov="Maya")
    assert scene["id"] == "S01"
    assert (book / "working-copy" / "S01-morning-locker-check.md").is_file()

    st = scaffold.book_status(book)
    assert st["total_scenes"] == 1
    assert st["total_chapters"] == 1
    assert st["drafted"] == 1
    assert st["locked"] == 0
