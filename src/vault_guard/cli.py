"""Command-line interface for vault-guard."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .exporter import export_vault
from .ignorefile import TARGETS, apply, plan
from .linter import lint_vault
from .scanner import scan_vault

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2


def _vault_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("vault_dir", help="path to the Obsidian vault (or any Markdown folder)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vault-guard",
        description="Lint Obsidian notes, find leaked secrets, generate agent ignore files, "
        "and export redacted context for AI coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_lint = sub.add_parser("lint", help="check frontmatter, required fields, wikilinks and duplicate titles")
    _vault_arg(p_lint)
    p_lint.add_argument("--require-fields", default="", metavar="a,b",
                        help="comma-separated frontmatter fields every note must define (e.g. title,tags)")
    p_lint.add_argument("--json", action="store_true", help="print machine-readable JSON")

    p_scan = sub.add_parser("scan", help="find secrets and sensitive files (values are always masked)")
    _vault_arg(p_scan)
    p_scan.add_argument("--json", action="store_true", help="print machine-readable JSON")

    p_ign = sub.add_parser("ignore", help="create or update .cursorignore / .claudeignore with a managed block")
    _vault_arg(p_ign)
    p_ign.add_argument("--targets", default="cursor,claude",
                       help="comma-separated list: cursor, claude (default: both)")
    p_ign.add_argument("--dry-run", action="store_true", help="show what would change without writing")

    p_exp = sub.add_parser("export", help="export notes into one redacted AI context bundle")
    _vault_arg(p_exp)
    p_exp.add_argument("--tag", help="only include notes with this tag (frontmatter or inline #tag)")
    p_exp.add_argument("--path", dest="subpath", help="only include notes under this subdirectory")
    p_exp.add_argument("--max-chars", type=int, help="maximum bundle size in characters")
    p_exp.add_argument("--out", help="write bundle to this file instead of stdout")
    return parser


def _check_vault(path: str) -> Path | None:
    vault = Path(path)
    if not vault.is_dir():
        print(f"vault-guard: error: '{path}' is not a directory", file=sys.stderr)
        return None
    return vault


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def cmd_lint(args: argparse.Namespace) -> int:
    vault = _check_vault(args.vault_dir)
    if vault is None:
        return EXIT_USAGE
    fields = [f for f in args.require_fields.split(",") if f.strip()]
    issues, n_notes = lint_vault(vault, fields)
    if args.json:
        print(json.dumps({
            "vault": str(vault),
            "notes_checked": n_notes,
            "issue_count": len(issues),
            "issues": [i.to_dict() for i in issues],
        }, indent=2, ensure_ascii=False))
    else:
        for i in issues:
            loc = f"{i.path}:{i.line}" if i.line else i.path
            print(f"{loc}: {i.rule}: {i.message}")
        status = _plural(len(issues), "issue") if issues else "no issues"
        print(f"Checked {_plural(n_notes, 'note')}, {status}.")
    return EXIT_FINDINGS if issues else EXIT_OK


def cmd_scan(args: argparse.Namespace) -> int:
    vault = _check_vault(args.vault_dir)
    if vault is None:
        return EXIT_USAGE
    findings = scan_vault(vault)
    if args.json:
        print(json.dumps({
            "vault": str(vault),
            "finding_count": len(findings),
            "findings": [f.to_dict() for f in findings],
        }, indent=2, ensure_ascii=False))
    else:
        for f in findings:
            loc = f"{f.path}:{f.line}" if f.line else f.path
            masked = f" [{f.masked}]" if f.masked else ""
            print(f"{loc}: {f.rule}: {f.message}{masked}")
        if findings:
            print(f"Found {_plural(len(findings), 'potential secret or sensitive file')}.")
        else:
            print("No secrets or sensitive files found.")
    return EXIT_FINDINGS if findings else EXIT_OK


def cmd_ignore(args: argparse.Namespace) -> int:
    vault = _check_vault(args.vault_dir)
    if vault is None:
        return EXIT_USAGE
    targets = [t.strip().lower() for t in args.targets.split(",") if t.strip()]
    unknown = [t for t in targets if t not in TARGETS]
    if not targets or unknown:
        print(f"vault-guard: error: unknown target(s): {', '.join(unknown) or '(none)'}; "
              f"choose from {', '.join(TARGETS)}", file=sys.stderr)
        return EXIT_USAGE
    results = plan(vault, targets)
    if not args.dry_run:
        apply(results)
    for r in results:
        verb = {"create": "create", "update": "update", "unchanged": "unchanged"}[r.action]
        prefix = "would " if args.dry_run and r.action != "unchanged" else ""
        print(f"{prefix}{verb}: {r.path.name}")
        if args.dry_run and r.action != "unchanged":
            for line in r.content.splitlines():
                print(f"  | {line}")
    return EXIT_OK


def cmd_export(args: argparse.Namespace) -> int:
    vault = _check_vault(args.vault_dir)
    if vault is None:
        return EXIT_USAGE
    if args.max_chars is not None and args.max_chars <= 0:
        print("vault-guard: error: --max-chars must be positive", file=sys.stderr)
        return EXIT_USAGE
    try:
        result = export_vault(vault, tag=args.tag, subpath=args.subpath, max_chars=args.max_chars)
    except (FileNotFoundError, ValueError) as exc:
        print(f"vault-guard: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if args.out:
        Path(args.out).write_text(result.text, encoding="utf-8")
    else:
        sys.stdout.write(result.text)
    summary = f"Exported {_plural(len(result.included), 'note')}, {len(result.text)} chars, " \
              f"{_plural(result.redactions, 'redaction')}, {len(result.skipped)} skipped"
    if result.truncated:
        summary += f", truncated ({len(result.omitted_for_budget)} notes omitted for budget)"
    print(summary + ".", file=sys.stderr)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    handlers = {"lint": cmd_lint, "scan": cmd_scan, "ignore": cmd_ignore, "export": cmd_export}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
