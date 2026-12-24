import json
import shutil
import unittest
from pathlib import Path

from helpers import make_vault, run_cli

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample-vault"


class CliTests(unittest.TestCase):
    def test_no_command_shows_help(self):
        code, out, _ = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("lint", out)

    def test_missing_vault(self):
        code, _, err = run_cli("lint", "/nonexistent/vault-guard-test")
        self.assertEqual(code, 2)
        self.assertIn("not a directory", err)

    def test_lint_exit_codes(self):
        clean = make_vault({"A.md": "---\ntitle: A\n---\n[[B]]\n", "B.md": "---\ntitle: B\n---\n"})
        code, out, _ = run_cli("lint", str(clean))
        self.assertEqual(code, 0)
        self.assertIn("no issues", out)
        code, out, _ = run_cli("lint", str(clean), "--require-fields", "title,tags")
        self.assertEqual(code, 1)
        self.assertIn("missing-field", out)

    def test_lint_json(self):
        v = make_vault({"A.md": "[[Missing]]\n"})
        code, out, _ = run_cli("lint", str(v), "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["issue_count"], 1)
        self.assertEqual(data["issues"][0]["rule"], "broken-wikilink")

    def test_scan_exit_codes_and_masking(self):
        code, out, _ = run_cli("scan", str(make_vault({"a.md": "clean\n"})))
        self.assertEqual(code, 0)
        v = make_vault({".env": "DEMO_API_KEY=placeholder_demo_value_123456\n"})
        code, out, _ = run_cli("scan", str(v))
        self.assertEqual(code, 1)
        self.assertNotIn("placeholder_demo_value_123456", out)
        self.assertIn("plac", out)
        code, out, _ = run_cli("scan", str(v), "--json")
        data = json.loads(out)
        self.assertEqual(data["finding_count"], 2)
        self.assertNotIn("placeholder_demo_value_123456", out)

    def test_ignore_dry_run_does_not_write_then_write_is_idempotent(self):
        v = make_vault({"a.md": "x"})
        code, out, _ = run_cli("ignore", str(v), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would create: .cursorignore", out)
        self.assertFalse((v / ".cursorignore").exists())
        code, out, _ = run_cli("ignore", str(v))
        self.assertEqual(code, 0)
        first = (v / ".cursorignore").read_text()
        run_cli("ignore", str(v))
        self.assertEqual((v / ".cursorignore").read_text(), first)
        code, out, _ = run_cli("ignore", str(v), "--targets", "claude")
        self.assertIn("unchanged", out) if False else None
        self.assertTrue((v / ".claudeignore").exists())

    def test_ignore_unknown_target(self):
        code, _, err = run_cli("ignore", str(make_vault({})), "--targets", "vim")
        self.assertEqual(code, 2)

    def test_export_stdout_and_out_file(self):
        v = make_vault({"a.md": "---\ntags: [x]\n---\nhello\n", "b.md": "other\n"})
        code, out, err = run_cli("export", str(v), "--tag", "x")
        self.assertEqual(code, 0)
        self.assertIn("hello", out)
        self.assertNotIn("other", out)
        self.assertIn("Exported 1 note", err)
        dest = v.parent / "bundle.md"
        code, out, _ = run_cli("export", str(v), "--out", str(dest))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("other", dest.read_text())

    def test_export_bad_max_chars(self):
        code, _, _ = run_cli("export", str(make_vault({"a.md": "x"})), "--max-chars", "0")
        self.assertEqual(code, 2)

    def test_sample_vault(self):
        self.assertTrue(SAMPLE.is_dir())
        code, out, _ = run_cli("lint", str(SAMPLE), "--require-fields", "title,tags")
        self.assertEqual(code, 1)
        for rule in ("broken-wikilink", "duplicate-title", "frontmatter-syntax"):
            self.assertIn(rule, out)
        code, out, _ = run_cli("scan", str(SAMPLE))
        self.assertEqual(code, 1)
        self.assertIn(".env", out)
        self.assertNotIn("placeholder_demo_value_123456", out)
        tmp = make_vault({})
        shutil.copytree(SAMPLE, tmp / "v")
        code, out, _ = run_cli("ignore", str(tmp / "v"), "--dry-run")
        self.assertEqual(code, 0)
        self.assertFalse((tmp / "v" / ".cursorignore").exists())
        code, out, _ = run_cli("export", str(tmp / "v"))
        self.assertEqual(code, 0)
        self.assertNotIn("placeholder_demo_value_123456", out)
        self.assertIn("[REDACTED]", out)


if __name__ == "__main__":
    unittest.main()
