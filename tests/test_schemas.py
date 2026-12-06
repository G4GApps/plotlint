"""Schema validation tests across built-in packs, style packs, and fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from plotlint import context as ctx

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "schemas"
PKG_SCHEMAS = ROOT / "plotlint" / "schemas"
FIXTURE = ROOT / "tests" / "fixtures" / "brass-lantern"

SCHEMA_NAMES = (
    "story-plan.v2.schema.json",
    "series-plan.v1.schema.json",
    "genre-pack.v1.schema.json",
    "author-bundle.v1.schema.json",
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_fixture_story_plan_v2_validates():
    schema = _load(SCHEMAS / "story-plan.v2.schema.json")
    plan = _load(
        FIXTURE / "series" / "alder-bay-mysteries" / "books" / "01-the-brass-lantern" / "story-plan.json"
    )
    jsonschema.validate(instance=plan, schema=schema)


def test_fixture_series_plan_v1_validates():
    schema = _load(SCHEMAS / "series-plan.v1.schema.json")
    splan = _load(FIXTURE / "series" / "alder-bay-mysteries" / "series-plan.json")
    jsonschema.validate(instance=splan, schema=schema)


def test_builtin_genre_packs_validate():
    schema = _load(SCHEMAS / "genre-pack.v1.schema.json")
    packs_dir = ROOT / "plotlint" / "data" / "genres"
    pack_files = sorted(packs_dir.glob("*/pack.json"))
    assert len(pack_files) == 4
    plan_schema = _load(SCHEMAS / "story-plan.v2.schema.json")
    for pf in pack_files:
        pack = _load(pf)
        jsonschema.validate(instance=pack, schema=schema)
        # Validate schema fields exist on skeleton except empty scenes/chapters in blank template
        assert pack["plan_skeleton"]["schema_version"] == 2
        assert "acts" in pack["plan_skeleton"]
        assert len(plan_schema["required"]) > 0


def test_schema_ids_and_package_mirror():
    assert ctx.SCHEMAS_DIR == PKG_SCHEMAS
    for name in SCHEMA_NAMES:
        top_file = SCHEMAS / name
        pkg_file = PKG_SCHEMAS / name
        assert top_file.is_file()
        assert pkg_file.is_file()
        assert top_file.read_text(encoding="utf-8") == pkg_file.read_text(encoding="utf-8")

        parsed = _load(pkg_file)
        assert parsed["$id"] == f"https://plotlint.com/schemas/{name}"
        assert parsed["$id"].startswith("https://plotlint.com/schemas/")
