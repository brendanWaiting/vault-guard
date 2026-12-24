import unittest

from helpers import make_vault
from vault_guard.exporter import export_vault


def base_files():
    return {
        "Home.md": "---\ntitle: Home\ntags: [index]\n---\nWelcome\n",
        "Projects/a.md": "---\ntags:\n  - AI\n  - project\n---\nProject A\n",
        "Projects/b.md": "Inline tag here #ai/agents and more text\n",
        "Daily/d.md": "---\ntags: daily\n---\nLog DEMO_API_KEY=placeholder_demo_value_123456\n",
        "Private/p.md": "private note\n",
        ".env": "DEMO_API_KEY=placeholder_demo_value_123456\n",
        ".obsidian/cfg.md": "hidden\n",
        ".cursorignore": "Private/\n",
    }


class ExportTests(unittest.TestCase):
    def test_exports_all_visible_notes_sorted(self):
        r = export_vault(make_vault(base_files()))
        self.assertEqual(r.included, ["Daily/d.md", "Home.md", "Projects/a.md", "Projects/b.md"])
        self.assertIn("<!-- source: Home.md -->", r.text)
        skipped = dict(r.skipped)
        self.assertEqual(skipped.get("Private/p.md"), "ignored")
        self.assertNotIn("hidden", r.text)

    def test_tag_filter_frontmatter_inline_and_nested(self):
        r = export_vault(make_vault(base_files()), tag="ai")
        self.assertEqual(r.included, ["Projects/a.md"])
        r = export_vault(make_vault(base_files()), tag="#AI/agents")
        self.assertEqual(r.included, ["Projects/b.md"])

    def test_path_filter(self):
        r = export_vault(make_vault(base_files()), subpath="Projects")
        self.assertEqual(r.included, ["Projects/a.md", "Projects/b.md"])

    def test_path_outside_vault_rejected(self):
        with self.assertRaises(ValueError):
            export_vault(make_vault(base_files()), subpath="..")

    def test_redaction(self):
        r = export_vault(make_vault(base_files()))
        self.assertEqual(r.redactions, 1)
        self.assertIn("DEMO_API_KEY=[REDACTED]", r.text)
        self.assertNotIn("placeholder_demo_value_123456", r.text)

    def test_sensitive_markdown_skipped(self):
        files = base_files()
        files["secrets.pem.md"] = "x"
        files["creds/.ssh/note.md"] = "x"
        r = export_vault(make_vault(files))
        self.assertNotIn("creds/.ssh/note.md", r.included)

    def test_char_budget_drops_whole_notes(self):
        files = {f"n{i}.md": ("word " * 60) + "\n" for i in range(5)}
        full = export_vault(make_vault(files))
        r = export_vault(make_vault(files), max_chars=800)
        self.assertLessEqual(len(r.text), 800)
        self.assertTrue(r.truncated)
        self.assertLess(len(r.included), len(full.included))
        self.assertEqual(len(r.included) + len(r.omitted_for_budget), 5)
        for p in r.included:
            self.assertIn(f"<!-- source: {p} -->", r.text)

    def test_char_budget_not_triggered_when_large(self):
        r = export_vault(make_vault(base_files()), max_chars=100000)
        self.assertFalse(r.truncated)


if __name__ == "__main__":
    unittest.main()
