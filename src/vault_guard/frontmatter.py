"""Minimal YAML frontmatter parser for Obsidian notes (stdlib only).

Supports the subset Obsidian users actually write:

* ``key: value`` scalars (plain, single- or double-quoted)
* inline lists: ``tags: [a, b]``
* block lists (``- item`` lines indented under a key)
* nested mappings (indented ``key: value`` lines under a key)
* comments and blank lines

It is deliberately not a full YAML implementation: anchors, block scalars
and flow mappings are reported as syntax issues rather than guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_KEY_RE = re.compile(r"^(?P<key>[^\s:#][^:]*?)\s*:(?:\s+(?P<value>.*))?\s*$")
_LIST_RE = re.compile(r"^-(?:\s+(?P<value>.*))?$")
_DELIM = "---"


@dataclass
class Frontmatter:
    """Result of parsing a note's frontmatter block."""

    present: bool = False
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[tuple[int, str]] = field(default_factory=list)
    body_start: int = 1  # 1-based line number where the note body begins
    end_line: int = 0  # 1-based line of the closing delimiter, 0 if none


def split_lines(text: str) -> list[str]:
    return text.lstrip("\ufeff").splitlines()


def _strip_comment(value: str) -> str:
    """Remove a trailing ``# comment`` that is not inside quotes."""
    quote = None
    for i, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or value[i - 1].isspace()):
            return value[:i].rstrip()
    return value.rstrip()


def _split_inline(inner: str) -> list[str] | None:
    items: list[str] = []
    buf = ""
    quote = None
    for ch in inner:
        if quote:
            buf += ch
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            buf += ch
        elif ch == ",":
            items.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if quote:
        return None
    if buf.strip() or items:
        items.append(buf.strip())
    return items


def parse_scalar(value: str) -> tuple[Any, str | None]:
    """Parse a scalar or inline list. Returns ``(value, error_message)``."""
    value = _strip_comment(value)
    if value == "":
        return None, None
    if value[0] in "'\"":
        q = value[0]
        if len(value) < 2 or value[-1] != q:
            return value, f"unterminated {q} quote"
        return value[1:-1], None
    if value.startswith("["):
        if not value.endswith("]"):
            return value, "unterminated inline list (missing ']')"
        parts = _split_inline(value[1:-1])
        if parts is None:
            return value, "unterminated quote inside inline list"
        out = []
        for p in parts:
            if p == "":
                return value, "empty item in inline list"
            v, err = parse_scalar(p)
            if err:
                return value, err
            out.append(v)
        return out, None
    if value.startswith("{"):
        return value, "flow mappings ({...}) are not supported"
    if value[0] in "&*!|>":
        return value, f"unsupported YAML construct starting with '{value[0]}'"
    low = value.lower()
    if low in ("true", "yes"):
        return True, None
    if low in ("false", "no"):
        return False, None
    if low in ("null", "~"):
        return None, None
    if re.fullmatch(r"-?\d+", value):
        return int(value), None
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value), None
    return value, None


@dataclass
class _Ctx:
    indent: int
    kind: str  # "map" | "list" | "pending"
    container: Any
    parent: Any = None  # for "pending": the dict holding the key
    key: str = ""


def parse(text: str) -> Frontmatter:
    """Parse the frontmatter block of a Markdown document."""
    lines = split_lines(text)
    fm = Frontmatter()
    if not lines or lines[0].strip() != _DELIM:
        return fm
    fm.present = True

    close = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() in (_DELIM, "..."):
            close = idx
            break
    if close is None:
        fm.errors.append((1, "frontmatter opened with '---' but never closed"))
        fm.body_start = len(lines) + 1
        return fm
    fm.end_line = close + 1
    fm.body_start = close + 2

    root: dict[str, Any] = {}
    stack: list[_Ctx] = [_Ctx(-1, "map", root)]

    for i in range(1, close):
        raw = lines[i]
        lineno = i + 1
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        lead = raw[: len(raw) - len(raw.lstrip())]
        if "\t" in lead:
            fm.errors.append((lineno, "tab character used for indentation"))
            continue
        indent = len(lead)
        content = raw.strip()
        is_item = bool(_LIST_RE.match(content))

        # Close contexts that are deeper than this line. A block list may sit
        # at the same indentation as its parent key.
        while len(stack) > 1:
            top = stack[-1]
            # Leave a context only when dedenting, or when a non-item line
            # follows block-list items written at their parent key's indent.
            leaves_flat_list = indent == top.indent and not is_item and top.kind == "list"
            if indent < top.indent or leaves_flat_list:
                stack.pop()
            else:
                break
        top = stack[-1]

        if top.kind == "pending":
            if is_item:
                lst: list[Any] = []
                top.parent[top.key] = lst
                top.kind, top.container, top.indent = "list", lst, indent
            elif _KEY_RE.match(content) and indent > top.indent:
                sub: dict[str, Any] = {}
                top.parent[top.key] = sub
                top.kind, top.container, top.indent = "map", sub, indent
            else:
                fm.errors.append((lineno, "unexpected indentation"))
                stack.pop()
                top = stack[-1]

        if top.kind == "list" and is_item:
            m = _LIST_RE.match(content)
            v, err = parse_scalar(m.group("value") or "")
            if err:
                fm.errors.append((lineno, err))
            top.container.append(v)
            continue

        if is_item:
            fm.errors.append((lineno, "list item without a parent key"))
            continue

        km = _KEY_RE.match(content)
        if not km:
            fm.errors.append((lineno, f"expected 'key: value', got {content!r}"))
            continue
        if top.kind != "map":
            fm.errors.append((lineno, "unexpected 'key: value' inside a list"))
            continue
        if top.indent == -1:
            top.indent = indent
        elif indent != top.indent:
            fm.errors.append((lineno, "inconsistent indentation"))

        target = top.container
        key = km.group("key").strip()
        if len(key) >= 2 and key[0] == key[-1] and key[0] in "'\"":
            key = key[1:-1]
        if key in target:
            fm.errors.append((lineno, f"duplicate key '{key}'"))
        raw_value = km.group("value")
        if raw_value is None or _strip_comment(raw_value) == "":
            target[key] = None
            stack.append(_Ctx(indent, "pending", None, target, key))
            continue
        value, err = parse_scalar(raw_value)
        if err:
            fm.errors.append((lineno, f"{err} (key '{key}')"))
        target[key] = value

    fm.data = root
    return fm


def as_list(value: Any) -> list[str]:
    """Normalise a frontmatter value (list, comma string, scalar) to strings."""
    if value is None:
        return []
    if isinstance(value, list):
        out: list[str] = []
        for v in value:
            out.extend(as_list(v))
        return out
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    return [str(value)]


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False
