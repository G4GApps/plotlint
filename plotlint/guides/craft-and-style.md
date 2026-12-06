# Craft & Style Packs Guide

PlotLint separates **universal craft rules**, **regional market rules**, and **author voice preferences** into composable style packs:

- `universal.json`: Catch-list clichés, reveal-cadence formulas, emotion naming, unearned evaluative adjectives, adverb/ornamental dialogue tags, `?` attributed with `said`, immediate duplicate phrases, comma-splice density, run-on ceilings, and repeated n-gram telltales.
- `en-us.json`: Flags British phrasing slips when drafting American-market fiction.
- `plain-spoken.json`: Concrete prose discipline against figurative abstractions (`STYLE-RULING`), teaser topic sentences, inanimate agency (`PERSONIFY-WATCH`), and referent-less ordinal ellipsis (`PLAIN-SPEECH`).

## Config Precedence Chain (Weakest to Strongest)

1. `authors/<author>/universe/universe-scrub.json` (`banned_names`, `ruling_watch`)
2. `series/<series>/series-scrub.json` (`banned_names`, `ruling_watch`)
3. `<book>/scrub-config.json` (book-local whitelists: `approved_literals`, `plain_speech_ok`, `pet_phrase_ok`, `stop_ngram_names`, etc.)
