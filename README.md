# PlotLint

**Scene-first Story Plan v2 plotting, structural regression, prose craft linting, local web studio, and publishing toolkit for fiction authors.**

PlotLint separates book planning and drafting (**Part 1: PlotLint**) from author websites and marketing automation (**Part 2: PlotLint Press**) using a clean one-way `author-bundle/v1` export contract.

## Features

- **Scene-First Story Plan v2**: Act-level and scene-level Beat Arc, external/internal stakes shifts, fair-play clue ledgers, structural clocks, personal stakes, narrative threads, and flexible scene-to-chapter grouping.
- **Zero Mandatory Runtime Dependencies**: Pure Python 3.10+ standard library core for Story Plan linting, structural regression, timeline validation, prose scrubbing, EPUB 3 / TXT building, bundle exporting, and the local web UI (`plotlint ui`).
- **Composable Genre & Style Packs**: Built-in genre packs (`cozy-mystery`, `ya-mystery`, `thriller`, `romance`) and composable prose style packs (`universal`, `en-us`, `plain-spoken`).
- **One-Command Publishing & Handoff**: Assemble scenes into EPUB 3, plain text, optional print PDF (`[print]`), optional audiobook (`[audio]`), and validated `author-bundle/v1` packages.

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,epub-images]"

plotlint init my-books --genre cozy-mystery
plotlint new book --series my-series --title "My First Mystery"
plotlint status
plotlint check
plotlint ui
```

## License

PlotLint CLI and core libraries are licensed under the **MIT License** (Copyright (c) 2026 G4GApps). See [LICENSE](LICENSE).

- Self-hosted author websites and publishing automation: [G4GApps/plotlint-press](https://github.com/G4GApps/plotlint-press) (GNU AGPL-3.0)
- Managed Cloud Studio & Hosted Press: [https://app.plotlint.com](https://app.plotlint.com)
