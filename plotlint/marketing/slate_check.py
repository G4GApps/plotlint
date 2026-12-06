"""Editorial slate, frontmatter, timestamp, social limit, and token validator."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_PLATFORM_LIMITS: dict[str, int] = {
    "bluesky": 300,
    "x": 280,
    "instagram": 2200,
    "facebook": 2000,
    "threads": 500,
}

_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_TOKEN_RE = re.compile(r"\{\{([^{}]+)\}\}")
_FM_OPEN_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n")
_FM_CLOSE_RE = re.compile(r"^---[ \t]*$", re.MULTILINE)


class _YamlParseError(ValueError):
    """Internal error raised on malformed YAML subset syntax."""


def _strip_comment(line: str) -> str:
    """Strip unquoted YAML comments (# preceded by whitespace or at line start)."""
    in_single = False
    in_double = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < len(line) and line[i + 1] == "'":
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            if ch == '"' and i > 0 and line[i - 1] == "\\":
                i += 1
                continue
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or line[i - 1].isspace():
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _split_key_value(text: str) -> tuple[str, str] | None:
    """Split 'key: value' respecting quoted keys and URLs/timestamps in values."""
    s = text.strip()
    if not s:
        return None
    if s[0] in ('"', "'"):
        quote = s[0]
        i = 1
        while i < len(s):
            if s[i] == "\\" and quote == '"':
                i += 2
                continue
            if s[i] == quote:
                if quote == "'" and i + 1 < len(s) and s[i + 1] == "'":
                    i += 2
                    continue
                rest = s[i + 1 :].lstrip()
                if rest.startswith(":"):
                    after = rest[1:]
                    if after == "" or after[0].isspace():
                        key = _parse_scalar(s[: i + 1])
                        return str(key), after.strip()
                return None
            i += 1
        return None

    m = re.match(r"^([^\s:#][^:#]*?)\s*:(?:\s+(.*)|\s*)$", s)
    if not m:
        return None
    key = m.group(1).strip()
    val = (m.group(2) or "").strip()
    return key, val


def _split_inline_items(inner: str) -> list[str]:
    """Split comma-separated items inside [...] or {...} respecting quotes and nesting."""
    items: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    depth = 0
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
        elif ch == '"' and not in_single:
            if not (i > 0 and inner[i - 1] == "\\"):
                in_double = not in_double
            buf.append(ch)
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
                buf.append(ch)
            elif ch in "]}":
                depth -= 1
                if depth < 0:
                    raise _YamlParseError("Unbalanced closing bracket")
                buf.append(ch)
            elif ch == "," and depth == 0:
                item = "".join(buf).strip()
                if not item:
                    raise _YamlParseError("Empty item in inline collection")
                items.append(item)
                buf = []
                i += 1
                continue
            else:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1

    if in_single or in_double or depth != 0:
        raise _YamlParseError("Unclosed quote or bracket in inline collection")
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_scalar(raw: str) -> Any:
    """Parse a YAML scalar or inline collection."""
    s = raw.strip()
    if not s:
        return ""

    if s[0] == "'":
        if len(s) < 2 or not s.endswith("'"):
            raise _YamlParseError(f"Unclosed single-quoted string: {raw}")
        inner = s[1:-1]
        # Validate no stray single quote unless doubled ''
        i = 0
        out: list[str] = []
        while i < len(inner):
            if inner[i] == "'":
                if i + 1 < len(inner) and inner[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                raise _YamlParseError(f"Unescaped single quote in: {raw}")
            out.append(inner[i])
            i += 1
        return "".join(out)

    if s[0] == '"':
        if len(s) < 2 or not s.endswith('"'):
            raise _YamlParseError(f"Unclosed double-quoted string: {raw}")
        try:
            return json.loads(s)
        except json.JSONDecodeError as exc:
            raise _YamlParseError(f"Invalid double-quoted string: {exc}") from exc

    if s.startswith("["):
        if not s.endswith("]"):
            raise _YamlParseError(f"Unclosed inline list: {raw}")
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item) for item in _split_inline_items(inner)]

    if s.startswith("{"):
        if not s.endswith("}"):
            raise _YamlParseError(f"Unclosed inline mapping: {raw}")
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out_dict: dict[str, Any] = {}
        for item in _split_inline_items(inner):
            kv = _split_key_value(item)
            if kv is None:
                raise _YamlParseError(f"Invalid inline mapping entry: {item}")
            k, v = kv
            out_dict[k] = _parse_scalar(v) if v else None
        return out_dict

    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"null", "~"}:
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _next_meaningful(lines: list[tuple[int, str]], idx: int) -> int | None:
    while idx < len(lines):
        if lines[idx][1].strip():
            return idx
        idx += 1
    return None


def _parse_block_scalar(
    raw_lines: list[str],
    idx: int,
    parent_indent: int,
    header: str,
) -> tuple[str, int]:
    style = header[0]
    chomp = header[1:] if len(header) > 1 else ""
    if chomp not in {"", "-", "+"}:
        raise _YamlParseError(f"Invalid block scalar indicator: {header}")

    collected: list[str] = []
    min_indent: int | None = None
    cur = idx
    while cur < len(raw_lines):
        line = raw_lines[cur]
        if "\t" in line[: len(line) - len(line.lstrip("\t "))]:
            raise _YamlParseError("Tab indentation is not allowed in YAML")
        stripped = line.strip()
        if not stripped:
            collected.append("")
            cur += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= parent_indent:
            break
        if min_indent is None or indent < min_indent:
            min_indent = indent
        collected.append(line)
        cur += 1

    if min_indent is None:
        return "", cur

    dedented = [line[min_indent:] if len(line) >= min_indent else "" for line in collected]
    while dedented and dedented[-1] == "" and chomp != "+":
        dedented.pop()

    if style == "|":
        text = "\n".join(dedented)
    else:
        # Folded scalar: join consecutive non-empty lines with spaces.
        paras: list[str] = []
        buf: list[str] = []
        for ln in dedented:
            if ln == "":
                if buf:
                    paras.append(" ".join(buf))
                    buf = []
                paras.append("")
            else:
                buf.append(ln.strip())
        if buf:
            paras.append(" ".join(buf))
        text = "\n".join(paras)

    if chomp == "":
        text += "\n"
    return text, cur


def _parse_yaml_subset(raw_text: str) -> dict[str, Any]:
    """Parse a clean subset of YAML (mappings, sequences, scalars, block strings)."""
    raw_lines = raw_text.splitlines()
    if not any(ln.strip() and not ln.strip().startswith("#") for ln in raw_lines):
        return {}

    cleaned: list[tuple[int, str]] = []
    for raw_ln in raw_lines:
        leading = raw_ln[: len(raw_ln) - len(raw_ln.lstrip(" \t"))]
        if "\t" in leading:
            raise _YamlParseError("Tab indentation is not allowed in YAML")
        indent = len(leading)
        stripped = _strip_comment(raw_ln).strip()
        cleaned.append((indent, stripped))

    def parse_value_after_colon(
        rest: str,
        next_idx: int,
        key_indent: int,
    ) -> tuple[Any, int]:
        if rest in {"|", "|-", "|+", ">", ">-", ">+"}:
            return _parse_block_scalar(raw_lines, next_idx, key_indent, rest)
        if rest:
            return _parse_scalar(rest), next_idx
        nxt = _next_meaningful(cleaned, next_idx)
        if nxt is None:
            return None, next_idx
        nxt_indent, nxt_text = cleaned[nxt]
        if nxt_indent > key_indent:
            if nxt_text == "-" or nxt_text.startswith("- "):
                return parse_sequence(nxt, nxt_indent)
            return parse_mapping(nxt, nxt_indent)
        if nxt_indent == key_indent and (nxt_text == "-" or nxt_text.startswith("- ")):
            return parse_sequence(nxt, nxt_indent)
        return None, next_idx

    def parse_mapping(start_idx: int, base_indent: int) -> tuple[dict[str, Any], int]:
        result: dict[str, Any] = {}
        idx = start_idx
        while idx < len(cleaned):
            nxt = _next_meaningful(cleaned, idx)
            if nxt is None:
                return result, len(cleaned)
            indent, text = cleaned[nxt]
            if indent < base_indent:
                return result, nxt
            if indent > base_indent:
                raise _YamlParseError(f"Unexpected indentation near: {text}")
            if text == "-" or text.startswith("- "):
                return result, nxt
            kv = _split_key_value(text)
            if kv is None:
                raise _YamlParseError(f"Expected 'key: value' mapping entry, got: {text}")
            key, rest = kv
            val, idx = parse_value_after_colon(rest, nxt + 1, indent)
            result[key] = val
        return result, idx

    def parse_sequence(start_idx: int, base_indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        idx = start_idx
        while idx < len(cleaned):
            nxt = _next_meaningful(cleaned, idx)
            if nxt is None:
                return items, len(cleaned)
            indent, text = cleaned[nxt]
            if indent < base_indent:
                return items, nxt
            if indent > base_indent:
                raise _YamlParseError(f"Unexpected indentation in list near: {text}")
            if not (text == "-" or text.startswith("- ")):
                return items, nxt

            raw_line = raw_lines[nxt]
            dash_pos = raw_line.find("-")
            after_raw = raw_line[dash_pos + 1 :]
            after_stripped = _strip_comment(after_raw).strip()

            if not after_stripped:
                child_idx = _next_meaningful(cleaned, nxt + 1)
                if child_idx is not None and cleaned[child_idx][0] > indent:
                    c_indent, c_text = cleaned[child_idx]
                    if c_text == "-" or c_text.startswith("- "):
                        val, idx = parse_sequence(child_idx, c_indent)
                    else:
                        val, idx = parse_mapping(child_idx, c_indent)
                else:
                    val, idx = None, nxt + 1
                items.append(val)
                continue

            kv = _split_key_value(after_stripped)
            if kv is not None:
                leading_spaces = len(after_raw) - len(after_raw.lstrip(" "))
                item_indent = dash_pos + 1 + max(leading_spaces, 1)
                key, rest = kv
                entry: dict[str, Any] = {}
                val, idx = parse_value_after_colon(rest, nxt + 1, item_indent)
                entry[key] = val
                more_idx = _next_meaningful(cleaned, idx)
                if more_idx is not None and cleaned[more_idx][0] == item_indent:
                    m_text = cleaned[more_idx][1]
                    if not (m_text == "-" or m_text.startswith("- ")):
                        extra, idx = parse_mapping(more_idx, item_indent)
                        entry.update(extra)
                items.append(entry)
                continue

            if after_stripped in {"|", "|-", "|+", ">", ">-", ">+"}:
                val, idx = _parse_block_scalar(raw_lines, nxt + 1, indent, after_stripped)
                items.append(val)
                continue

            items.append(_parse_scalar(after_stripped))
            idx = nxt + 1

        return items, idx

    first = _next_meaningful(cleaned, 0)
    if first is None:
        return {}
    root_indent, root_text = cleaned[first]
    if root_text == "-" or root_text.startswith("- "):
        raise _YamlParseError("Top-level frontmatter must be a mapping, not a list")
    parsed, end_idx = parse_mapping(first, root_indent)
    leftover = _next_meaningful(cleaned, end_idx)
    if leftover is not None:
        raise _YamlParseError(f"Unexpected trailing YAML near: {cleaned[leftover][1]}")
    return parsed


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str]:
    """Parse leading YAML-subset or JSON frontmatter, returning (data_or_none, body)."""
    m_open = _FM_OPEN_RE.match(text)
    if not m_open:
        return None, text

    rest = text[m_open.end() :]
    m_close = _FM_CLOSE_RE.search(rest)
    if not m_close:
        return None, text

    raw_fm = rest[: m_close.start()]
    after_close = rest[m_close.end() :]
    if after_close.startswith("\r\n"):
        body = after_close[2:]
    elif after_close.startswith("\n"):
        body = after_close[1:]
    else:
        body = after_close

    stripped_fm = raw_fm.strip()
    if stripped_fm.startswith("{"):
        try:
            data = json.loads(stripped_fm)
        except json.JSONDecodeError:
            return None, body
        if not isinstance(data, dict):
            return None, body
        return data, body

    try:
        data = _parse_yaml_subset(raw_fm)
    except _YamlParseError:
        return None, body
    return data, body


def _is_valid_iso_utc(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not _ISO_UTC_RE.fullmatch(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _extract_riders(fm: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    """Normalize social/platforms rider entries into [(platform, rider_dict, text)]."""
    riders: list[tuple[str, dict[str, Any], str]] = []
    for key in ("social", "platforms"):
        block = fm.get(key)
        if block is None:
            continue
        if isinstance(block, list):
            for idx, item in enumerate(block):
                if not isinstance(item, dict):
                    riders.append((f"{key}[{idx}]", {"_invalid": True}, ""))
                    continue
                if item.get("enabled") is False:
                    continue
                platform = str(
                    item.get("platform")
                    or item.get("network")
                    or item.get("channel")
                    or ""
                ).strip().lower()
                text = _extract_rider_text(item)
                riders.append((platform, item, text))
        elif isinstance(block, dict):
            for plat, item in block.items():
                platform = str(plat).strip().lower()
                if isinstance(item, str):
                    riders.append((platform, {"text": item}, item))
                elif isinstance(item, dict):
                    if item.get("enabled") is False:
                        continue
                    riders.append((platform, item, _extract_rider_text(item)))
                else:
                    riders.append((platform, {"_invalid": True}, ""))
        else:
            riders.append((key, {"_invalid": True}, ""))
    return riders


def _extract_rider_text(item: dict[str, Any]) -> str:
    for text_key in ("text", "copy", "body", "content", "message"):
        val = item.get(text_key)
        if isinstance(val, str):
            return val
    return ""


def _walk_strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for val in node.values():
            yield from _walk_strings(val)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_strings(item)


def check_slate(
    paths: list[str | Path],
    *,
    required_fields: tuple[str, ...] = ("title", "publish_at"),
    platform_limits: dict[str, int] | None = None,
    known_tokens: set[str] | None = None,
) -> dict[str, Any]:
    """Validate slate markdown frontmatter, timestamps, social limits, and {{tokens}}."""
    raw_list = [paths] if isinstance(paths, (str, Path)) else list(paths)
    files: list[Path] = []
    for item in raw_list:
        p = Path(item)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.md")))
        else:
            files.append(p)

    limits = dict(DEFAULT_PLATFORM_LIMITS)
    if platform_limits:
        for k, v in platform_limits.items():
            limits[str(k).strip().lower()] = int(v)

    errors: list[dict[str, Any]] = []

    def add_error(file_path: Path, code: str, message: str, **extra: Any) -> None:
        rec: dict[str, Any] = {"file": str(file_path), "code": code, "message": message}
        rec.update(extra)
        errors.append(rec)

    for path in files:
        text = path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)
        if fm is None:
            add_error(path, "frontmatter", "Missing or malformed YAML/JSON frontmatter")
            continue

        for field in required_fields:
            val = fm.get(field)
            missing = (
                field not in fm
                or val is None
                or (isinstance(val, str) and not val.strip())
                or (isinstance(val, (list, dict)) and len(val) == 0)
            )
            if missing:
                add_error(
                    path,
                    "missing-field",
                    f"Missing or empty required field '{field}'",
                    field=field,
                )

        for ts_field in ("publish_at", "send_at"):
            if ts_field in fm and fm[ts_field] is not None:
                if not _is_valid_iso_utc(fm[ts_field]):
                    add_error(
                        path,
                        "invalid-timestamp",
                        f"Field '{ts_field}' must be ISO UTC YYYY-MM-DDTHH:MM:SSZ, got {fm[ts_field]!r}",
                        field=ts_field,
                    )

        for platform, rider, rider_text in _extract_riders(fm):
            if rider.get("_invalid"):
                add_error(
                    path,
                    "invalid-rider",
                    f"Invalid social rider entry for '{platform}'",
                    platform=platform,
                )
                continue

            if "post_at" in rider and rider["post_at"] is not None:
                if not _is_valid_iso_utc(rider["post_at"]):
                    add_error(
                        path,
                        "invalid-timestamp",
                        f"Social rider '{platform}' post_at must be ISO UTC YYYY-MM-DDTHH:MM:SSZ, got {rider['post_at']!r}",
                        field="post_at",
                        platform=platform,
                    )

            if platform and platform in limits:
                limit = limits[platform]
                length = len(rider_text)
                if length > limit:
                    add_error(
                        path,
                        "char-limit",
                        f"{platform} copy is {length} chars (limit {limit})",
                        platform=platform,
                        length=length,
                        limit=limit,
                    )

        if known_tokens is not None:
            seen_unknown: set[str] = set()
            for chunk in [*_walk_strings(fm), body]:
                for m in _TOKEN_RE.finditer(chunk):
                    tok = m.group(1).strip()
                    if tok not in known_tokens and tok not in seen_unknown:
                        seen_unknown.add(tok)
                        add_error(
                            path,
                            "unknown-token",
                            f"Unknown template token '{{{{{tok}}}}}'",
                            token=tok,
                        )

    return {
        "ok": len(errors) == 0,
        "files_checked": len(files),
        "errors": errors,
    }


def format_slate_report(report: dict[str, Any]) -> str:
    """Format a check_slate result dict into a human-readable summary."""
    status = "PASS" if report.get("ok") else "FAIL"
    files_checked = report.get("files_checked", 0)
    errors = report.get("errors", [])
    lines = [f"=== slate_check ({status}): {files_checked} file(s), {len(errors)} error(s) ==="]
    for err in errors:
        lines.append(
            f"  [{err.get('code', 'error')}] {err.get('file', '')}: {err.get('message', '')}"
        )
    return "\n".join(lines)
