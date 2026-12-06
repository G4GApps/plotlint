---
name: plan-book
description: Plan or validate a Story Plan v2 book using acts[], scene-first SNN units, fair-play clues, and chapter groupings.
---

# Plan Story Plan v2

1. Read the series genre pack via `plotlint status <book>` or inspect `story-plan.json`.
2. Fill `brief`, `clock`, `antagonist`, and Act-level `acts[].beats` before drafting scenes.
3. Add sequential scenes (`plotlint new scene "<Title>" --book <book> --act A1 --chapter 1`) with concrete `ext`/`int` stakes shifts, `clues_in`/`clues_out`, and `threads`.
4. Run structural verification after every plan change:
   ```bash
   plotlint plan lint <book>
   plotlint plan timeline <book>
   ```
5. Resolve all `PL-*` errors cleanly before unlocking drafting for an act.
