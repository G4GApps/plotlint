---
name: publish-handoff
description: Assemble chapters from scenes, build EPUB/TXT/Print deliverables, run marketing spoiler checks, and export an author-bundle/v1 handoff for PlotLint Press.
---

# Publish & Handoff

1. Confirm the full manuscript passes quality gates:
   ```bash
   plotlint check <book>
   plotlint plan sweep <book>
   ```
2. Build reader deliverables:
   ```bash
   plotlint build epub <book>
   plotlint build txt <book>
   ```
3. Scan marketing copy & social slates against book embargoes:
   ```bash
   plotlint marketing spoiler path/to/posts/*.md --book <book>
   plotlint marketing slate path/to/posts/*.md
   ```
4. Export the validated `author-bundle/v1` package for PlotLint Press:
   ```bash
   plotlint export-bundle <workspace-or-book> --out path/to/handoff-bundle
   ```
