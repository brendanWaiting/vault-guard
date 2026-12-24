import unittest

import helpers  # noqa: F401
from vault_guard import frontmatter as fm


class FrontmatterTests(unittest.TestCase):
    def test_no_frontmatter(self):
        r = fm.parse("# Title\n\nbody\n")
        self.assertFalse(r.present)
        self.assertEqual(r.errors, [])

    def test_scalars_and_types(self):
        r = fm.parse("---\ntitle: Hello\ncount: 3\nratio: 1.5\ndraft: true\nempty:\n---\nbody")
        self.assertTrue(r.present)
        self.assertEqual(r.errors, [])
        self.assertEqual(r.data["title"], "Hello")
        self.assertEqual(r.data["count"], 3)
        self.assertEqual(r.data["ratio"], 1.5)
        self.assertIs(r.data["draft"], True)
        self.assertIsNone(r.data["empty"])
        self.assertEqual(r.body_start, 8)

    def test_inline_list(self):
        r = fm.parse("---\ntags: [a, b, \"c d\"]\n---\n")
        self.assertEqual(r.data["tags"], ["a", "b", "c d"])
        self.assertEqual(r.errors, [])

    def test_block_list_indented_and_flat(self):
        for text in ("---\ntags:\n  - a\n  - b\n---\n", "---\ntags:\n- a\n- b\n---\n"):
            r = fm.parse(text)
            self.assertEqual(r.data["tags"], ["a", "b"], text)
            self.assertEqual(r.errors, [], text)

    def test_nested_mapping(self):
        r = fm.parse("---\nmeta:\n  author: me\n  year: 2026\ntitle: x\n---\n")
        self.assertEqual(r.data, {"meta": {"author": "me", "year": 2026}, "title": "x"})
        self.assertEqual(r.errors, [])

    def test_comments_and_quoted_hash(self):
        r = fm.parse('---\n# comment\ntitle: "a # b" # trailing\n---\n')
        self.assertEqual(r.data["title"], "a # b")
        self.assertEqual(r.errors, [])

    def test_unclosed_frontmatter(self):
        r = fm.parse("---\ntitle: x\nbody\n")
        self.assertTrue(r.present)
        self.assertIn("never closed", r.errors[0][1])

    def test_bad_line_reports_line_number(self):
        r = fm.parse("---\ntitle: ok\nthis is not yaml\n---\n")
        self.assertEqual(r.errors[0][0], 3)
        self.assertIn("expected", r.errors[0][1])

    def test_unterminated_inline_list(self):
        r = fm.parse("---\ntags: [a, b\n---\n")
        self.assertTrue(any("inline list" in m for _, m in r.errors))

    def test_unterminated_quote(self):
        r = fm.parse('---\ntitle: "oops\n---\n')
        self.assertTrue(any("quote" in m for _, m in r.errors))

    def test_duplicate_key(self):
        r = fm.parse("---\ntitle: a\ntitle: b\n---\n")
        self.assertTrue(any("duplicate key" in m for _, m in r.errors))

    def test_tab_indentation(self):
        r = fm.parse("---\ntags:\n\t- a\n---\n")
        self.assertTrue(any("tab" in m for _, m in r.errors))

    def test_bom_is_ignored(self):
        r = fm.parse("\ufeff---\ntitle: x\n---\n")
        self.assertTrue(r.present)
        self.assertEqual(r.data["title"], "x")

    def test_as_list(self):
        self.assertEqual(fm.as_list("a, b"), ["a", "b"])
        self.assertEqual(fm.as_list(["a", ["b"]]), ["a", "b"])
        self.assertEqual(fm.as_list(None), [])


if __name__ == "__main__":
    unittest.main()
