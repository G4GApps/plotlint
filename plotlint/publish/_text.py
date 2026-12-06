"""Shared pure-stdlib typography and markdown formatting helpers for plotlint.publish."""

from __future__ import annotations

import html
import re

_LEADING_COMMENT_RE = re.compile(r"\A\ufeff?(?:\s*<!--.*?-->)+\s*", re.DOTALL)
_SCENE_BREAK_RE = re.compile(r"^(?:\*\s*\*\s*\*|\*\*\*|---)$")

_ONES = (
    "",
    "ONE",
    "TWO",
    "THREE",
    "FOUR",
    "FIVE",
    "SIX",
    "SEVEN",
    "EIGHT",
    "NINE",
    "TEN",
    "ELEVEN",
    "TWELVE",
    "THIRTEEN",
    "FOURTEEN",
    "FIFTEEN",
    "SIXTEEN",
    "SEVENTEEN",
    "EIGHTEEN",
    "NINETEEN",
)
_TENS = (
    "",
    "",
    "TWENTY",
    "THIRTY",
    "FORTY",
    "FIFTY",
    "SIXTY",
    "SEVENTY",
    "EIGHTY",
    "NINETY",
)


def strip_leading_comment(text: str) -> str:
    """Strip UTF-8 BOM and leading HTML comment headers such as <!-- S01: ... -->."""
    cleaned = _LEADING_COMMENT_RE.sub("", text)
    return cleaned.strip()


def number_to_words(n: int) -> str:
    """Convert chapter numbers 1..99 to uppercase English words (e.g. ONE, TWENTY-ONE)."""
    if n <= 0 or n > 99:
        return str(n)
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}-{_ONES[ones]}"


def educate(text: str) -> str:
    """Convert straight quotes, double/triple hyphens, and ellipses to typographic punctuation."""
    if not text:
        return text

    # Ellipsis and dashes
    out = text.replace("...", "…")
    out = re.sub(r"(?<=\d)--(?=\d)", "–", out)
    out = re.sub(r"---|--", "—", out)

    # Opening double quotes
    out = re.sub(r'(^|[\s(\[{\u2014\u2013\u2018])"', r"\1“", out)
    out = re.sub(r'^([*_]+)"(?=\S)', r"\1“", out, flags=re.MULTILINE)
    out = re.sub(r'([\s(\[{\u2014\u2013\u2018][*_]+)"(?=\S)', r"\1“", out)
    # Remaining double quotes are closing
    out = out.replace('"', "”")

    # Contractions & possessives in the middle of words
    out = re.sub(r"(?<=\w)'(?=\w)", "’", out)
    # Leading elisions such as 'twas, 'tis, '90s, 'em
    out = re.sub(
        r"(^|[\s(\[{“\u2014\u2013])'(?=(?:twas|tis|til|em|cause|bout|\d{2}s?)\b)",
        r"\1’",
        out,
        flags=re.IGNORECASE,
    )
    # Opening single quotes
    out = re.sub(r"(^|[\s(\[{\u2014\u2013\u201c])'(?=\S)", r"\1‘", out)
    # Remaining single quotes are closing / plural possessive
    out = out.replace("'", "’")
    return out


def is_scene_break(block: str, scene_sep: str = "* * *") -> bool:
    """Return True when a paragraph block represents a scene break."""
    stripped = block.strip()
    if not stripped:
        return False
    if scene_sep and stripped == scene_sep.strip():
        return True
    return bool(_SCENE_BREAK_RE.match(stripped))


def split_blocks(markdown: str) -> list[str]:
    """Split markdown text on blank lines into trimmed non-empty blocks."""
    return [b.strip() for b in re.split(r"\r?\n\s*\r?\n", markdown) if b.strip()]


def inline_markdown_to_xhtml(text: str, *, smart_quotes: bool = True) -> str:
    """Convert inline markdown emphasis and quotes into XML-escaped XHTML fragment."""
    s = " ".join(line.strip() for line in text.splitlines())
    if smart_quotes:
        s = educate(s)
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(?!\s)(.+?)(?<!\s)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"(?<!\w)_(?!\s)([^_\n]+?)(?<!\s)_(?!\w)", r"<em>\1</em>", s)
    return s


def inline_markdown_to_txt(text: str, *, smart_quotes: bool = True) -> str:
    """Convert inline markdown emphasis and quotes into plain-text genre_expectations."""
    s = " ".join(line.strip() for line in text.splitlines())
    if smart_quotes:
        s = educate(s)
    s = re.sub(r"\*\*(?!\s)(.+?)(?<!\s)\*\*", r"\1", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"_\1_", s)
    return s
