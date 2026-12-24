import unittest

from helpers import make_vault
from vault_guard.linter import lint_vault, link_target


def rules(issues):
    return sorted(i.rule for i in issues)


class LinkTargetTests(unittest.TestCase):
    def test_alias_and_heading(self):
        self.assertEqual(link_target("note"), "note")
        self.assertEqual(link_target("note|alias"), "note")
        self.assertEqual(link_target("note#heading"), "note")
        self.assertEqual(link_target("note#heading|alias"), "note")
        self.assertEqual(link_target("folder/note#h"), "folder/note")


class LintTests(unittest.TestCase):
    def test_clean_vault(self):
        v = make_vault({
            "A.md": "---\ntitle: A\n---\n[[B]] [[folder/C|see c]] [[B#Part]] ![[img.png]] [[#local]]\n",
            "B.md": "---\ntitle: B\n---\n## Part\n",
            "folder/C.md": "C\n",
            "img.png": "",
        })
        issues, n = lint_vault(v)
        self.assertEqual(issues, [])
        self.assertEqual(n, 3)

    def test_broken_wikilink(self):
        v = make_vault({"A.md": "ok [[B]]\nbad [[Missing|alias]]\n", "B.md": ""})
        issues, _ = lint_vault(v)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].rule, "broken-wikilink")
        self.assertEqual(issues[0].line, 2)
        self.assertIn("Missing", issues[0].message)

    def test_links_in_code_are_ignored(self):
        fence = chr(96) * 3
        v = make_vault({"A.md": fence + "\n[[Nope]]\n" + fence + "\nand " + chr(96) + "[[AlsoNope]]" + chr(96) + "\n"})
        issues, _ = lint_vault(v)
        self.assertEqual(issues, [])

    def test_relative_link(self):
        v = make_vault({"folder/A.md": "[[../B]] [[./C]]\n", "B.md": "", "folder/C.md": ""})
        issues, _ = lint_vault(v)
        self.assertEqual(issues, [])

    def test_required_fields(self):
        v = make_vault({
            "A.md": "---\ntitle: A\ntags: [x]\n---\n",
            "B.md": "---\ntitle: B\ntags: []\n---\n",
            "C.md": "no frontmatter\n",
        })
        issues, _ = lint_vault(v, ["title", "tags"])
        got = {(i.path, i.rule) for i in issues}
        self.assertIn(("B.md", "missing-field"), got)
        self.assertIn(("C.md", "missing-frontmatter"), got)
        self.assertFalse(any(p == "A.md" for p, _ in got))

    def test_frontmatter_syntax_error(self):
        v = make_vault({"A.md": "---\ntitle: A\n"})
        issues, _ = lint_vault(v)
        self.assertEqual(rules(issues), ["frontmatter-syntax"])

    def test_duplicate_titles_by_name_and_frontmatter(self):
        v = make_vault({
            "Reading List.md": "",
            "Archive/Reading List.md": "",
            "X.md": "---\ntitle: Same\n---\n",
            "Y.md": "---\ntitle: same\n---\n",
        })
        issues, _ = lint_vault(v)
        dups = [i for i in issues if i.rule == "duplicate-title"]
        self.assertEqual(len(dups), 4)
        self.assertEqual({i.path for i in dups}, {"Reading List.md", "Archive/Reading List.md", "X.md", "Y.md"})

    def test_hidden_dirs_skipped(self):
        v = make_vault({"A.md": "[[B]]", ".obsidian/B.md": "", ".trash/Old.md": "[[Gone]]"})
        issues, n = lint_vault(v)
        self.assertEqual(n, 1)
        self.assertEqual(rules(issues), ["broken-wikilink"])

    def test_broken_markdown_link(self):
        v = make_vault({"A.md": "[x](missing.md) [ok](B.md) [web](https://example.com)\n", "B.md": ""})
        issues, _ = lint_vault(v)
        self.assertEqual(rules(issues), ["broken-link"])


if __name__ == "__main__":
    unittest.main()
