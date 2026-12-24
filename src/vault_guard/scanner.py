"""Secret and sensitive-file scanning for Obsidian vaults.

Pattern prefixes are assembled from fragments at import time so that this
source file itself never contains a string shaped like a real credential
(which keeps GitHub push protection and secret scanners quiet).
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv"}

SENSITIVE_FILE_PATTERNS = (
    ".env",
    ".env.*",
    "*.env",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.keystore",
    "*.jks",
    "*.mobileprovision",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "service-account*.json",
)

SENSITIVE_DIR_NAMES = (".ssh", ".aws", ".gnupg")

SCANNABLE_SUFFIXES = {
    ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".env", ".sh", ".py", ".js", ".ts", ".csv", ".xml", "",
}

MAX_FILE_BYTES = 5 * 1024 * 1024

_QUOTES = "'\"" + chr(96)
_DASHES = "-" * 5


def _p(*parts: str) -> str:
    return "".join(parts)


# (rule id, compiled regex). The whole match is the value to mask.
SECRET_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private-key", re.compile(_p(_DASHES, "BEGIN (?:[A-Z0-9]+ )?PRI", "VATE KEY(?: BLOCK)?", _DASHES))),
    ("openai-key", re.compile(_p(r"\b", "s", "k", r"-(?:proj-|svcacct-|ant-)?[A-Za-z0-9_-]{20,}"))),
    ("github-token", re.compile(_p(r"\b(?:", "gh", "[pousr]_", "|", "github", "_pat_)[A-Za-z0-9_]{20,}"))),
    ("aws-access-key", re.compile(_p(r"\b(?:", "AK", "IA|AS", "IA", ")[0-9A-Z]{16}" + r"\b"))),
    ("google-api-key", re.compile(_p(r"\b", "AI", "za", r"[0-9A-Za-z_-]{35}\b"))),
    ("slack-token", re.compile(_p(r"\b", "xo", "x[abprs]-", r"[0-9A-Za-z-]{10,}"))),
    ("stripe-key", re.compile(_p(r"\b(?:", "s", "k|r", "k", ")_live_[0-9A-Za-z]{16,}"))),
]

_ASSIGN_KEY = (
    r"(?:[A-Za-z0-9_.-]*?)(?:api[_-]?key|secret(?:[_-]?key)?|access[_-]?token|"
    r"auth[_-]?token|token|password|passwd|pwd|client[_-]?secret)"
)
_Q = "[" + re.escape(_QUOTES) + "]"
_NOT_VALUE = r"[^\s" + re.escape(_QUOTES) + ",;#]"
ASSIGNMENT_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?P<key>" + _ASSIGN_KEY + r")" + _Q + r"?\s*[:=]\s*"
    r"(?P<q>" + _Q + r"?)(?P<secret>" + _NOT_VALUE + r"{6,})(?P=q)"
)


@dataclass
class Finding:
    path: str
    line: int
    rule: str
    message: str
    masked: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def mask(value: str) -> str:
    """Mask a secret, keeping at most a short prefix and never the full value."""
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    keep = min(4, len(value) // 4)
    return value[:keep] + "*" * min(12, len(value) - keep)


def is_sensitive_filename(name: str) -> bool:
    low = name.lower()
    if low.endswith((".example", ".sample", ".template")):
        return False
    return any(fnmatch.fnmatchcase(low, pat.lower()) for pat in SENSITIVE_FILE_PATTERNS)


def _skip_value(value: str) -> bool:
    return value.startswith(("[REDACTED", "$", "os.", "process.env", "env."))


def scan_text(text: str, rel_path: str = "") -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        covered: list[tuple[int, int]] = []
        for rule, rx in SECRET_RULES:
            for m in rx.finditer(line):
                covered.append((m.start(), m.end()))
                findings.append(
                    Finding(rel_path, lineno, rule, "possible " + rule.replace("-", " "), mask(m.group(0)))
                )
        for m in ASSIGNMENT_RE.finditer(line):
            s, e = m.span("secret")
            if any(s < ce and cs < e for cs, ce in covered):
                continue
            value = m.group("secret")
            if _skip_value(value):
                continue
            findings.append(
                Finding(rel_path, lineno, "secret-assignment",
                        "secret-looking assignment to '" + m.group("key") + "'", mask(value))
            )
    return findings


def iter_vault_files(vault: Path):
    """Yield files under *vault*, pruning VCS/dependency directories."""
    for root, dirs, files in os.walk(vault):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(root) / name


def scan_vault(vault: Path) -> list[Finding]:
    vault = Path(vault)
    findings: list[Finding] = []
    for path in iter_vault_files(vault):
        relp = path.relative_to(vault)
        rel = relp.as_posix()
        if is_sensitive_filename(path.name):
            findings.append(Finding(rel, 0, "sensitive-file", "sensitive file should not live in a shared vault"))
        elif any(p.lower() in SENSITIVE_DIR_NAMES for p in relp.parts[:-1]):
            findings.append(Finding(rel, 0, "sensitive-dir", "file inside a sensitive directory"))
        if not (path.suffix.lower() in SCANNABLE_SUFFIXES or path.name.lower().startswith(".env")):
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        findings.extend(scan_text(text, rel))
    return findings


def redact(text: str) -> tuple[str, int]:
    """Replace detected secret values with REDACTED marker. Returns (text, count)."""
    count = 0
    out_lines = []
    for line in text.splitlines(keepends=True):
        spans: list[tuple[int, int]] = []
        for _rule, rx in SECRET_RULES:
            for m in rx.finditer(line):
                spans.append((m.start(), m.end()))
        for m in ASSIGNMENT_RE.finditer(line):
            if _skip_value(m.group("secret")):
                continue
            spans.append(m.span("secret"))
        if spans:
            spans.sort()
            merged: list[list[int]] = []
            for s, e in spans:
                if merged and s <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], e)
                else:
                    merged.append([s, e])
            for s, e in reversed(merged):
                line = line[:s] + "[REDACTED]" + line[e:]
                count += 1
        out_lines.append(line)
    return "".join(out_lines), count
