"""Generate and idempotently update agent ignore files (.cursorignore, .claudeignore)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BEGIN_MARK = "# >>> vault-guard >>>"
END_MARK = "# <<< vault-guard <<<"

TARGETS: dict[str, str] = {
    "cursor": ".cursorignore",
    "claude": ".claudeignore",
}

MANAGED_PATTERNS: tuple[str, ...] = (
    "# Secrets and credentials",
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.keystore",
    "*.jks",
    "*.mobileprovision",
    "**/id_rsa",
    "**/id_ed25519",
    "**/.ssh/",
    "**/.aws/",
    "**/credentials.json",
    "**/service-account*.json",
    "",
    "# Local app state and trash (noisy, sometimes contains cached secrets)",
    ".obsidian/plugins/*/data.json",
    ".trash/",
)


def render_block() -> str:
    return "\n".join([BEGIN_MARK, *MANAGED_PATTERNS, END_MARK]) + "\n"


def merge(existing: str | None) -> str:
    """Return the ignore-file content with the managed block added or refreshed.

    User rules outside the managed block are preserved verbatim.
    """
    block = render_block()
    if existing is None or existing == "":
        return block

    lines = existing.splitlines(keepends=True)
    start = end = None
    for i, line in enumerate(lines):
        if line.strip() == BEGIN_MARK and start is None:
            start = i
        elif line.strip() == END_MARK and start is not None and end is None:
            end = i
            break

    if start is not None and end is not None:
        return "".join(lines[:start]) + block + "".join(lines[end + 1:])

    # No (complete) block yet: append, keeping a blank separator line.
    prefix = existing if existing.endswith("\n") else existing + "\n"
    if not prefix.endswith("\n\n"):
        prefix += "\n"
    return prefix + block


@dataclass
class IgnoreResult:
    target: str
    path: Path
    action: str  # "create" | "update" | "unchanged"
    content: str


def plan(vault: Path, targets: list[str]) -> list[IgnoreResult]:
    results = []
    for t in targets:
        if t not in TARGETS:
            raise ValueError(f"unknown target '{t}' (choose from: {', '.join(TARGETS)})")
        path = Path(vault) / TARGETS[t]
        existing = path.read_text(encoding="utf-8") if path.exists() else None
        new = merge(existing)
        if existing is None:
            action = "create"
        elif new == existing:
            action = "unchanged"
        else:
            action = "update"
        results.append(IgnoreResult(t, path, action, new))
    return results


def apply(results: list[IgnoreResult]) -> None:
    for r in results:
        if r.action != "unchanged":
            r.path.write_text(r.content, encoding="utf-8")


# ---------------------------------------------------------------------------
# Minimal gitignore-style matching, used by export to honour ignore files.
# ---------------------------------------------------------------------------

def _glob_to_regex(pattern: str) -> str:
    import re

    out = ""
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**", i):
            j = i + 2
            if j < len(pattern) and pattern[j] == "/":
                out += "(?:.*/)?"
                i = j + 1
            else:
                out += ".*"
                i = j
            continue
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        else:
            out += re.escape(c)
        i += 1
    return out


class IgnoreRules:
    """Very small subset of gitignore semantics (enough for vault ignore files)."""

    def __init__(self) -> None:
        import re

        self._re = re
        self.rules: list[tuple[object, bool, bool]] = []  # (regex, negated, dir_only)

    def add_text(self, text: str) -> None:
        for raw in text.splitlines():
            line = raw.rstrip()
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            negated = line.startswith("!")
            if negated:
                line = line[1:]
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            anchored = "/" in line
            line = line.lstrip("/")
            body = _glob_to_regex(line)
            if anchored:
                rx = "^" + body + "(?:/.*)?$"
            else:
                rx = "^(?:.*/)?" + body + "(?:/.*)?$"
            self.rules.append((self._re.compile(rx), negated, dir_only))

    def add_file(self, path: Path) -> None:
        if path.is_file():
            self.add_text(path.read_text(encoding="utf-8", errors="replace"))

    def is_ignored(self, rel_path: str) -> bool:
        ignored = False
        for rx, negated, _dir_only in self.rules:
            if rx.match(rel_path):  # type: ignore[attr-defined]
                ignored = not negated
        return ignored
