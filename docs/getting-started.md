# Getting Started with PlotLint

PlotLint is a scene-first Story Plan v2 plotting, continuity, prose craft linting, local web studio, and publishing toolkit for fiction authors. Full documentation and live JSON Schemas are hosted at [https://plotlint.com](https://plotlint.com).

## 1. Install PlotLint

PlotLint's core engine uses Python 3.10+ and the Python standard library with zero mandatory runtime dependencies:

```bash
pip install plotlint
```

Optional extras add print-ready PDF interiors (`plotlint[print]`), EPUB cover resizing (`plotlint[epub-images]`), and local audiobook proofing (`plotlint[audio]`):

```bash
pip install "plotlint[epub-images,print]"
```

## 2. Create a Workspace, Series, Book, and Scene

Initialize a studio workspace and scaffold your first book and scene:

```bash
plotlint init my-books --author "Clara Vance" --series "Alder Bay Mysteries" --genre cozy-mystery
cd my-books
plotlint new book "The Brass Lantern" --series alder-bay-mysteries --number 1
plotlint new scene "Morning Alarm" --book 01-the-brass-lantern --act A1 --chapter 1 --pov "Clara"
```

Generated `story-plan.json` and `series-plan.json` files reference the canonical schemas at:

- `https://plotlint.com/schemas/story-plan.v2.schema.json`
- `https://plotlint.com/schemas/series-plan.v1.schema.json`

## 3. Open the Local Web Studio

Launch the interactive browser workbench (`plotlint ui`) to inspect your Story Plan, chapter cards, scene editor, and prose diagnostics:

```bash
plotlint ui .
```

## 4. Check Structure, Continuity, and Prose Craft

Run the full check suite (Story Plan lint, canon regression, timeline validation, and style-pack prose scrubbing) from the CLI:

```bash
plotlint status 01-the-brass-lantern
plotlint check 01-the-brass-lantern
plotlint plan sweep 01-the-brass-lantern
plotlint lock S01 01-the-brass-lantern
```

## 5. Build Manuscripts (`.epub`, `.docx`, `.txt`, `.pdf`)

Assemble locked `manuscript/` (or `working-copy/`) scenes into finished formats:

```bash
# Standard-manuscript Word document (.docx) — 12pt Times New Roman, double-spaced, 1-inch margins
plotlint build docx 01-the-brass-lantern

# EPUB 3 ebook and plain-text manuscript
plotlint build epub 01-the-brass-lantern
plotlint build txt 01-the-brass-lantern

# Print-ready interior PDF (requires plotlint[print])
plotlint build print 01-the-brass-lantern --trim 5.5x8.5
```

## 6. One-Click Handoff to PlotLint Press

Export a validated `author-bundle/v1` package directly, or push it into a **PlotLint Press** author website repository in one command with `plotlint press-sync`:

```bash
# Export an author-bundle/v1 package
plotlint export-bundle . --out exports/bundle

# Or export, import, and verify against your PlotLint Press site in one step
plotlint press-sync . --site-dir ../my-author-site
```

You can also store `"press_site_dir": "../my-author-site"` inside `plotlint.json` so `plotlint press-sync` requires no flags.

For schema specifications, Story Plan v2 guides, and PlotLint Press deployment instructions, visit [https://plotlint.com/docs](https://plotlint.com/docs).
