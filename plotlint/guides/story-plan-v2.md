# Story Plan v2 Architecture Guide

PlotLint implements a **true scene-first multi-level Story Plan**:

1. **Macro Frame (`brief`, `clock`, `antagonist`, `personal_stakes`, `genre_milestones`)**
   - Anchor genre expectations, protagonist goals, core stakes, and premise line.
   - Establish a structural countdown clock (`clock.intro_scene` -> `clock.expires_scene`) and ensure the antagonist appears on page early enough for fair play (`on_page_by_scene` / `on_page_by_pct`).

2. **Acts (`acts[]` — Level 1)**
   - Every Act carries its own complete **Scene Beat Arc** (`inciting`, `complication`, `turn`, `dilemma`, `climax`, `resolution`) enforced by `PL-ACT-BEATS`.

3. **Scenes (`scenes[]` — Primary Unit of Analysis)**
   - Each scene has a stable sequential ID (`S01`, `S02`, ...) matching `working-copy/SNN-slug.md` and `manuscript/SNN-slug.md`.
   - Scenes carry stakes shifts (`ext`, `int`), optional or full Scene-level Beat Arc, `clues_in` / `clues_out`, and narrative `threads[]`.

4. **Chapters (`chapters[]` — Grouping Containers)**
   - Chapters wrap ordered lists of scene IDs (`["S01", "S02"]`). Reordering or regrouping scenes into chapters never requires renaming files or rewriting scene IDs.
   - Multi-thread chapters weave at least two active threads (`PL-BRAID-DENSITY`), verified automatically on save and lint.
