"""Shared helpers. Secret-looking fixtures are built by concatenation so that
no committed file contains a literal credential that push protection blocks."""

from __future__ import annotations

import io
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def fake_openai_key() -> str:
    return "s" + "k-" + "test" + "A1b2" * 8


def fake_github_token() -> str:
    return "gh" + "p_" + "Z9y8" * 9


def fake_aws_key() -> str:
    return "AK" + "IA" + "ABCDEFGHIJKLMNOP"


def fake_private_key_header() -> str:
    return "-" * 5 + "BEGIN " + "PRIVATE KEY" + "-" * 5


def make_vault(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp(prefix="vg-test-"))
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return root


def run_cli(*argv: str) -> tuple[int, str, str]:
    from vault_guard.cli import main

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()
