---
name: draft-scene
description: Draft a scene against its PlotLint Story Plan v2 structural brief without violating continuity or secret embargoes.
---

# Draft a Scene (`SNN`)

1. Pull the machine brief first so every Beat, Stakes Shift, Clue, and Embargo is in front of you:
   ```bash
   plotlint plan slice <book> --scene S01
   ```
2. Draft prose directly into `working-copy/SNN-<slug>.md` without leaking any `EMBARGO` term listed before its `reveal_scene`.
3. Ensure every character listed in `avatars` appears naturally and every `canon.json` `required_beats[SNN]` item lands on the page.
4. Immediately validate the new scene:
   ```bash
   plotlint plan regression <book> --scene S01
   plotlint scrub working-copy/S01-*.md --book <book>
   ```
