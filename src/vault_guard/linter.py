"""Vault linting: frontmatter, required fields, wikilinks, duplicate titles."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote

from . import frontmatter as fm_mod
from .frontmatter import as_list
from .scanner import SKIP_DIRS, iter_vault_files

NOTE_SUFFIXES = {".md", ".markdown"}

# [[target]], [[target|alias]], [[target#heading]], ![[embed]]
WIKILINK_RE = re.compile(r"!?\[\[(?P<inner>[^\[\]\n]+?)\]\]")
MDLINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\((?P<href>[^)\s]+)\)")
FENCE_RE = re.compile(r"^\s*(?P<fence>" + chr(96) + "{3,}|~{3,})")
INLINE_CODE_RE = re.compile(chr(96) + r"+[^" + chr(96) + r"\n]*" + chr(96) + "+")


@dataclass
class Issue:
    path: str
    line: int
    rule: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def _is_hidden(rel: Path) -> bool:
    return any(p.startswith(".") or p in SKIP_DIRS for p in rel.parts)


def collect_files(vault: Path) -> list[Path]:
    return [p for p in iter_vault_files(vault) if not _is_hidden(p.relative_to(vault))]


class LinkIndex:
    """Resolves Obsidian-style link targets against the files in a vault."""

    def __init__(self, vault: Path, files: list[Path]) -> None:
        self.vault = vault
        self.by_path: dict[str, str] = {}
        self.by_name: dict[str, list[str]] = defaultdict(list)
        for f in files:
            rel = f.relative_to(vault).as_posix()
            self.by_path[rel.lower()] = rel
            self.by_name[f.name.lower()].append(rel)
            if f.suffix.lower() in NOTE_SUFFIXES:
                self.by_path[rel[: -len(f.suffix)].lower()] = rel
                self.by_name[f.stem.lower()].append(rel)

    def resolve(self, target: str, source_rel: str) -> bool:
        t = unquote(target).strip().replace("\\", "/")
        if not t:
            return True  # [[#heading]] refers to the current note
        key = t.lower().lstrip("/")
        if key in self.by_path:
            return True
        # Relative to the folder of the linking note.
        base = Path(source_rel).parent
        rel_candidate = (base / t).as_posix().lower()
        norm = _normpath(rel_candidate)
        if norm in self.by_path:
            return True
        name = Path(key).name
        if "/" not in key and (name in self.by_name):
            return True
        return False


def _normpath(p: str) -> str:
    parts: list[str] = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts)


def _strip_code(lines: list[str]) -> list[str]:
    """Blank out fenced and inline code so links inside code are not checked."""
    out = []
    fence: str | None = None
    for line in lines:
        m = FENCE_RE.match(line)
        if fence is None and m:
            fence = m.group("fence")[0]
            out.append("")
            continue
        if fence is not None:
            if m and m.group("fence")[0] == fence:
                fence = None
            out.append("")
            continue
        out.append(INLINE_CODE_RE.sub("", line))
    return out


def link_target(inner: str) -> str:
    """Extract the note part of a wikilink body: drop alias and heading/block."""
    inner = inner.replace("\\|", "|")
    target = inner.split("|", 1)[0]
    target = target.split("#", 1)[0]
    target = target.split("^", 1)[0] if "#" not in inner else target
    return target.strip()


def note_title(path: Path, fm: fm_mod.Frontmatter) -> str:
    t = fm.data.get("title") if fm.present else None
    if isinstance(t, str) and t.strip():
        return t.strip()
    return path.stem


def lint_vault(vault: Path, require_fields: list[str] | None = None) -> tuple[list[Issue], int]:
    """Lint all notes in *vault*. Returns (issues, number_of_notes_checked)."""
    vault = Path(vault)
    require_fields = [f.strip() for f in (require_fields or []) if f.strip()]
    files = collect_files(vault)
    index = LinkIndex(vault, files)
    notes = [f for f in files if f.suffix.lower() in NOTE_SUFFIXES]
    issues: list[Issue] = []
    titles: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for note in notes:
        rel = note.relative_to(vault).as_posix()
        try:
            text = note.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            issues.append(Issue(rel, 0, "unreadable", f"cannot read note: {exc.__class__.__name__}"))
            continue
        fm = fm_mod.parse(text)
        for lineno, msg in fm.errors:
            issues.append(Issue(rel, lineno, "frontmatter-syntax", msg))

        for field in require_fields:
            if not fm.present:
                issues.append(Issue(rel, 1, "missing-frontmatter", f"no frontmatter (required field '{field}')"))
            elif field not in fm.data or fm_mod.is_empty(fm.data.get(field)):
                issues.append(Issue(rel, 1, "missing-field", f"required field '{field}' is missing or empty"))

        titles[note_title(note, fm).casefold()].append((rel, note_title(note, fm)))

        lines = fm_mod.split_lines(text)
        code_free = _strip_code(lines)
        for i, line in enumerate(code_free):
            lineno = i + 1
            if fm.present and lineno < fm.body_start and lineno <= max(fm.end_line, 1):
                # Frontmatter wikilinks are quoted strings; still check them.
                pass
            for m in WIKILINK_RE.finditer(line):
                inner = m.group("inner")
                target = link_target(inner)
                if not index.resolve(target, rel):
                    issues.append(Issue(rel, lineno, "broken-wikilink", f"[[{target}]] does not resolve to a note or file"))
            for m in MDLINK_RE.finditer(line):
                href = m.group("href")
                if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith("#"):
                    continue
                href_path = href.split("#", 1)[0]
                if href_path and not index.resolve(href_path, rel):
                    issues.append(Issue(rel, lineno, "broken-link", f"link target '{href_path}' not found"))

    for _key, group in sorted(titles.items()):
        if len(group) > 1:
            paths = sorted(p for p, _ in group)
            for p in paths:
                others = ", ".join(o for o in paths if o != p)
                issues.append(Issue(p, 1, "duplicate-title", f"title '{group[0][1]}' is also used by {others}"))

    issues.sort(key=lambda x: (x.path, x.line, x.rule))
    return issues, len(notes)


def note_tags(fm: fm_mod.Frontmatter, body: str) -> set[str]:
    tags = {t.lstrip("#").casefold() for t in as_list(fm.data.get("tags"))} if fm.present else set()
    for m in re.finditer(r"(?<![\w&/])#([\w/-]*[A-Za-z_/-][\w/-]*)", body):
        tags.add(m.group(1).casefold())
    return tags
