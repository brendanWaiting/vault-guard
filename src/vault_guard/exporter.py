"""Build a single, redacted AI-context bundle from selected vault notes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import frontmatter as fm_mod
from .ignorefile import TARGETS, IgnoreRules
from .linter import NOTE_SUFFIXES, collect_files, note_tags
from .scanner import SENSITIVE_DIR_NAMES, is_sensitive_filename, redact

IGNORE_FILES = (".gitignore", ".vaultignore", *TARGETS.values())
TRUNCATION_MARK = "\n\n<!-- vault-guard: truncated to fit --max-chars -->\n"


@dataclass
class ExportResult:
    text: str
    included: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (path, reason)
    redactions: int = 0
    truncated: bool = False
    omitted_for_budget: list[str] = field(default_factory=list)


def _load_ignores(vault: Path) -> IgnoreRules:
    rules = IgnoreRules()
    for name in IGNORE_FILES:
        rules.add_file(vault / name)
    return rules


def _skip_reason(rel: Path, rules: IgnoreRules) -> str | None:
    if any(p.startswith(".") for p in rel.parts):
        return "hidden"
    if is_sensitive_filename(rel.name):
        return "sensitive-file"
    if any(p.lower() in SENSITIVE_DIR_NAMES for p in rel.parts[:-1]):
        return "sensitive-dir"
    if rules.is_ignored(rel.as_posix()):
        return "ignored"
    return None


def export_vault(
    vault: Path,
    tag: str | None = None,
    subpath: str | None = None,
    max_chars: int | None = None,
) -> ExportResult:
    vault = Path(vault)
    rules = _load_ignores(vault)
    base = vault
    if subpath:
        base = (vault / subpath).resolve()
        if not base.is_dir():
            raise FileNotFoundError(f"--path '{subpath}' is not a directory inside the vault")
        if vault.resolve() not in (base, *base.parents):
            raise ValueError("--path must stay inside the vault")

    want_tag = tag.lstrip("#").casefold() if tag else None
    result = ExportResult(text="")
    sections: list[str] = []

    notes = sorted(
        (p for p in collect_files(vault) if p.suffix.lower() in NOTE_SUFFIXES),
        key=lambda p: p.relative_to(vault).as_posix(),
    )
    for note in notes:
        rel = note.relative_to(vault)
        rels = rel.as_posix()
        if base != vault and base not in note.resolve().parents:
            continue
        reason = _skip_reason(rel, rules)
        if reason:
            result.skipped.append((rels, reason))
            continue
        try:
            text = note.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            result.skipped.append((rels, "unreadable"))
            continue
        fm = fm_mod.parse(text)
        lines = fm_mod.split_lines(text)
        body = "\n".join(lines[fm.body_start - 1:]) if fm.present else text
        if want_tag and want_tag not in note_tags(fm, body):
            continue
        clean, n = redact(text.lstrip("\ufeff").strip("\n"))
        result.redactions += n
        sections.append(f"<!-- source: {rels} -->\n{clean}\n")
        result.included.append(rels)

    def header(n: int) -> str:
        noun = "note" if n == 1 else "notes"
        return (
            f"# Vault export ({n} {noun}"
            + (f", tag={tag}" if tag else "")
            + (f", path={subpath}" if subpath else "")
            + ")\n\n"
        )

    sep = "\n---\n\n"
    full = header(len(sections)) + sep.join(sections)
    if max_chars is not None and len(full) > max_chars:
        result.truncated = True
        kept: list[str] = []
        size = len(header(len(sections)))
        for i, sec in enumerate(sections):
            add = len(sec) + (len(sep) if kept else 0)
            if size + add <= max_chars:
                kept.append(sec)
                size += add
            else:
                # Try to fit a truncated prefix of this note if there is room.
                room = max_chars - size - (len(sep) if kept else 0) - len(TRUNCATION_MARK)
                if room > 200:
                    kept.append(sec[:room].rstrip() + TRUNCATION_MARK)
                    result.omitted_for_budget.extend(result.included[i + 1:])
                else:
                    result.omitted_for_budget.extend(result.included[i:])
                break
        result.included = result.included[: len(kept)]
        full = header(len(kept)) + sep.join(kept)
        if len(full) > max_chars:
            full = full[:max_chars]
    result.text = full
    return result
