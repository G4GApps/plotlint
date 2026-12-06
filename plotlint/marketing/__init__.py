"""Marketing compliance, spoiler-checking, and editorial slate validation for PlotLint."""

from .slate_check import (
    DEFAULT_PLATFORM_LIMITS,
    check_slate,
    format_slate_report,
    parse_frontmatter,
)
from .spoiler_check import (
    check_spoilers,
    collect_spoiler_rules,
    format_spoiler_report,
)

__all__ = [
    "DEFAULT_PLATFORM_LIMITS",
    "check_slate",
    "check_spoilers",
    "collect_spoiler_rules",
    "format_slate_report",
    "format_spoiler_report",
    "parse_frontmatter",
]
