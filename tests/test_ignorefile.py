import unittest

from helpers import make_vault
from vault_guard.ignorefile import BEGIN_MARK, END_MARK, IgnoreRules, apply, merge, plan


class MergeTests(unittest.TestCase):
    def test_new_file_is_managed_block(self):
        out = merge(None)
        self.assertTrue(out.startswith(BEGIN_MARK))
        self.assertTrue(out.rstrip().endswith(END_MARK))
        self.assertIn(".env", out.splitlines())
        self.assertIn("*.keystore", out.splitlines())

    def test_appends_and_preserves_user_rules(self):
        user = "# my rules\nDrafts/\n"
        out = merge(user)
        self.assertTrue(out.startswith(user))
        self.assertEqual(out.count(BEGIN_MARK), 1)

    def test_missing_trailing_newline(self):
        out = merge("Drafts/")
        self.assertTrue(out.startswith("Drafts/\n"))
        self.assertEqual(out.count(BEGIN_MARK), 1)

    def test_idempotent(self):
        once = merge("# mine\nfoo\n")
        self.assertEqual(merge(once), once)
        self.assertEqual(merge(merge(None)), merge(None))

    def test_refreshes_stale_block_and_keeps_rules_around_it(self):
        stale = "before.md\n" + BEGIN_MARK + "\nold-pattern\n" + END_MARK + "\nafter.md\n"
        out = merge(stale)
        self.assertNotIn("old-pattern", out)
        self.assertTrue(out.startswith("before.md\n"))
        self.assertTrue(out.endswith("\nafter.md\n"))
        self.assertEqual(out.count(BEGIN_MARK), 1)
        self.assertEqual(merge(out), out)


class PlanTests(unittest.TestCase):
    def test_create_update_unchanged_and_dry_run(self):
        v = make_vault({".cursorignore": "custom/\n"})
        res = plan(v, ["cursor", "claude"])
        self.assertEqual([r.action for r in res], ["update", "create"])
        self.assertFalse((v / ".claudeignore").exists())  # plan never writes
        apply(res)
        self.assertTrue((v / ".claudeignore").exists())
        self.assertIn("custom/", (v / ".cursorignore").read_text())
        again = plan(v, ["cursor", "claude"])
        self.assertEqual([r.action for r in again], ["unchanged", "unchanged"])

    def test_unknown_target(self):
        v = make_vault({})
        with self.assertRaises(ValueError):
            plan(v, ["vscode"])


class IgnoreRulesTests(unittest.TestCase):
    def test_matching(self):
        r = IgnoreRules()
        r.add_text("# c\n.env\n*.pem\nsecret/\n!keep.pem\n**/cache/\n")
        self.assertTrue(r.is_ignored(".env"))
        self.assertTrue(r.is_ignored("deep/dir/.env"))
        self.assertTrue(r.is_ignored("a/b.pem"))
        self.assertFalse(r.is_ignored("keep.pem"))
        self.assertTrue(r.is_ignored("secret/note.md"))
        self.assertTrue(r.is_ignored("x/cache/y.md"))
        self.assertFalse(r.is_ignored("ok.md"))


if __name__ == "__main__":
    unittest.main()
