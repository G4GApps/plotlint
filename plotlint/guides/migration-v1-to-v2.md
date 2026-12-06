# Migrating Story Plan v1 Books to PlotLint v2

If you have an older chapter-first v1 project (`working-copy/01-slug.md` with 1 scene per chapter, `on_page_by`, `intro_ch`/`pays_ch`), run:

```bash
plotlint migrate-v1 path/to/v1-book --out path/to/v2-book
```

What `migrate-v1` does non-destructively:
- Leaves your original `v1-book` untouched.
- Maps each chapter `ch` into sequential `S01..SNN` scene entries and derives `acts[]` from `brief.three_act`.
- Builds `chapters[]` grouping `[S01]..[SNN]`, so you can immediately group multiple scenes per chapter.
- Converts `on_page_by`, `clock`, `clues`, and `genre_milestones` chapter numbers into scene IDs.
- Renames copied prose files from `NN-slug.md` to `SNN-slug.md` inside `working-copy/` and `manuscript/`.
- Validates cleanly against `schemas/story-plan.v2.schema.json`.
