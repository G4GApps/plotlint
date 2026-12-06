"""Zero-IP hygiene test ensuring PlotLint contains zero third-party book/methodology IP."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Build patterns via concatenation so this test file never matches its own literals.
FORBIDDEN_PATTERNS = [
    re.compile(r"\b" + "repair" + r"[\s_-]*" + "cafe" + r"\b", re.I),
    re.compile(r"\b" + "delilah" + r"\b", re.I),
    re.compile(r"\b" + "faber" + r"\b", re.I),
    re.compile(r"\b" + "maple" + r"\s+" + "grove" + r"\b", re.I),
    re.compile(r"\b" + "spruce" + r"\s+" + "creek" + r"\b", re.I),
    re.compile(r"\b" + "fixed" + r"\s+to\s+" + "death" + r"\b", re.I),
    re.compile(r"\b" + "fair" + r"\s+" + "sabotage" + r"\b", re.I),
    re.compile(r"\b" + "john" + r"\s+" + "tanner" + r"\b", re.I),
    re.compile(r"\b" + "ferrule" + r"\b", re.I),
    # Competitor methodology / trademark / terminology hygiene
    re.compile(r"\b" + "story" + r"[\s_-]*" + "grid" + r"\b", re.I),
    re.compile(r"\b" + "series" + r"[\s_-]*" + "grid" + r"\b", re.I),
    re.compile(r"\b" + "five" + r"[\s_-]*" + "commandments" + r"\b", re.I),
    re.compile(r"\b" + "commandments?" + r"\b", re.I),
    re.compile(r"\b" + "fool" + "scap" + r"\b", re.I),
    re.compile(r"\b" + "obligatory" + r"[\s_-]*(scene|moment)s?\b", re.I),
    re.compile(r"\b" + "objects" + r"[\s_-]*" + "of" + r"[\s_-]*" + "desire" + r"\b", re.I),
    re.compile(r"\b" + "controlling" + r"[\s_-]*" + "idea" + r"\b", re.I),
    re.compile(r"\b" + "best" + r"[\s_-]*" + "bad" + r"\b", re.I),
    re.compile(r"\b" + "irreconcilable" + r"\b", re.I),
    re.compile(r"\b" + "progressive" + r"[\s_-]*" + "complication" + r"\b", re.I),
    re.compile(r"\b" + "beginning" + r"[\s_-]*" + "hook" + r"\b", re.I),
    re.compile(r"\b" + "middle" + r"[\s_-]*" + "build" + r"\b", re.I),
    re.compile(r"\b" + "ending" + r"[\s_-]*" + "payoff" + r"\b", re.I),
    re.compile(r"\b" + "shawn" + r"[\s_-]*" + "coyne" + r"\b", re.I),
    re.compile(r"\b" + "story" + r"[\s_-]*" + "law" + r"\b", re.I),
    re.compile(r"\b" + "value" + r"[\s_-]*" + "shift" + r"s?\b", re.I),
    re.compile(r"\b" + "global" + r"[\s_-]+" + "story" + r"\b", re.I),
    re.compile(r"\b" + "frac" + "tal" + r"\b", re.I),
    re.compile(r"\b" + "con" + "scious" + r"\b", re.I),
    re.compile(r"\b" + "uncon" + "scious" + r"\b", re.I),
    re.compile(r"\b" + "fate" + r"\s+worse\s+than\s+" + "death" + r"\b", re.I),
    re.compile(r"\b" + "world" + "view" + r"\b", re.I),
    re.compile(r"\b" + "tyr" + "anny" + r"\b", re.I),
    re.compile(r"\b" + "self-" + "betrayal" + r"\b", re.I),
    re.compile(r"\b" + "pol" + "arity" + r"\b", re.I),
    re.compile(r"\b" + "arch" + "plot" + r"\b", re.I),
    re.compile(r"\b" + "content_" + "external" + r"\b", re.I),
    re.compile(r"\b" + "content_" + "internal" + r"\b", re.I),
    re.compile(r"\b" + "fc-" + "(form|field|inline)" + r"\b", re.I),
    re.compile(r"\b" + "(base|normalized)_" + "fc" + r"\b"),
    re.compile(r"\b" + "fc_" + "(val|res)" + r"\b"),
    re.compile(r"\b" + "DEFAULT_GENRE_" + "SIX" + r"\b"),
    re.compile(r"\b" + r"turns\s+no\s+" + "value" + r"\b", re.I),
    re.compile(r"\b" + r"Scene\s+" + "Scene" + r"\b"),
    re.compile(r"\b" + r"stakes\s+" + "trajectory" + r"\b", re.I),
    re.compile(r"\b" + r"External\s+" + "Genre" + r"\b"),
    re.compile(r"\b" + r"Internal\s+" + "Genre" + r"\b"),
    re.compile(r"\b" + r"Genre\s+" + "Laws?" + r"\b", re.I),
    re.compile(r"\b" + "PL-" + "GRID" + r"\b"),
    re.compile(r"\b" + "SG" + r"-[A-Z0-9_-]+\b"),
    re.compile(r'"' + "SG" + r'"'),
    re.compile(r"\b" + "5" + "C" + r"\b"),
]

TEXT_EXTENSIONS = {".py", ".json", ".md", ".toml", ".html", ".css", ".js", ".txt", ".yml", ".yaml"}
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", "dist", "build", "plotlint.egg-info"}


def test_zero_ip_in_repository():
    offenses: list[str] = []
    for path in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for pat in FORBIDDEN_PATTERNS:
            for m in pat.finditer(content):
                offenses.append(f"{path.relative_to(ROOT)}: matched '{m.group(0)}'")
    assert not offenses, "Found forbidden IP strings:\n" + "\n".join(offenses[:20])
