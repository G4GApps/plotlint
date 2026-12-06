---
name: scrub-prose
description: Run mechanical craft scrubbing, bleed analysis, word-heat detection, and lock gating on drafted scenes.
---

# Scrub Prose & Lock Scene

1. Run per-scene and book-wide mechanical checks:
   ```bash
   plotlint scrub working-copy/S01-*.md --book <book>
   plotlint bleed <book>
   plotlint heat <book>
   plotlint ceilings <book>
   ```
2. Fix hard craft hits (`KILL-LIST`, `EMOTION-NAMING`, `QUESTION-TAG`, `PLAIN-SPEECH`, etc.). If a literal physical use matches a `STYLE-RULING`, record a dated rule in `<book>/scrub-config.json` `approved_literals`.
3. Once `plotlint check <book>` passes cleanly, lock validated scenes into `manuscript/`:
   ```bash
   plotlint lock S01 <book>
   ```
