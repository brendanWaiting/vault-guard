import unittest

from helpers import (
    fake_aws_key,
    fake_github_token,
    fake_openai_key,
    fake_private_key_header,
    make_vault,
)
from vault_guard.scanner import is_sensitive_filename, mask, redact, scan_text, scan_vault


class MaskTests(unittest.TestCase):
    def test_mask_never_returns_full_value(self):
        for v in ("abc", "12345678", "placeholder_demo_value_123456", fake_openai_key()):
            m = mask(v)
            self.assertNotEqual(m, v)
            self.assertIn("*", m)
            self.assertLessEqual(len(m) - m.count("*"), 4)

    def test_mask_empty(self):
        self.assertEqual(mask(""), "")


class FilenameTests(unittest.TestCase):
    def test_sensitive_names(self):
        for n in (".env", ".env.local", ".env.production", "server.pem", "cert.P12",
                  "release.keystore", "app.mobileprovision", "id_rsa", "prod.env"):
            self.assertTrue(is_sensitive_filename(n), n)

    def test_templates_and_normal_files(self):
        for n in (".env.example", "notes.md", "environment.md", "keynote.txt"):
            self.assertFalse(is_sensitive_filename(n), n)


class ScanTextTests(unittest.TestCase):
    def assertRule(self, text, rule):
        rules = [f.rule for f in scan_text(text)]
        self.assertIn(rule, rules, rules)

    def test_provider_prefixes(self):
        self.assertRule("key = " + fake_openai_key(), "openai-key")
        self.assertRule("token: " + fake_github_token(), "github-token")
        self.assertRule(fake_aws_key(), "aws-access-key")
        self.assertRule(fake_private_key_header(), "private-key")

    def test_generic_assignments(self):
        for line in ("API_KEY=abcdefgh12345", "db_password: hunter2hunter2", 'SECRET = "s3cr3t-value"',
                     "auth_token: zzzz9999yyyy"):
            self.assertRule(line, "secret-assignment")

    def test_provider_match_not_double_counted(self):
        found = scan_text("OPENAI_API_KEY=" + fake_openai_key())
        self.assertEqual(len(found), 1)

    def test_ignores_plain_text_and_references(self):
        self.assertEqual(scan_text("Just a normal note about tokens and passwords."), [])
        self.assertEqual(scan_text("API_KEY=$OPENAI_API_KEY"), [])
        self.assertEqual(scan_text("token: os.environ"), [])

    def test_output_is_masked(self):
        secret = fake_openai_key()
        f = scan_text(secret)[0]
        self.assertNotIn(secret, f.masked)
        self.assertNotIn(secret[4:], f.masked)

    def test_line_numbers(self):
        found = scan_text("line one\n\nPASSWORD=abcdefgh\n")
        self.assertEqual(found[0].line, 3)


class ScanVaultTests(unittest.TestCase):
    def test_vault_findings(self):
        v = make_vault({
            ".env": "DEMO_API_KEY=placeholder_demo_value_123456\n",
            "certs/client.p12": "binary",
            "notes/clean.md": "nothing here\n",
            "notes/leak.md": "aws " + fake_aws_key() + "\n",
            ".ssh/config": "Host x\n",
        })
        found = scan_vault(v)
        pairs = {(f.path, f.rule) for f in found}
        self.assertIn((".env", "sensitive-file"), pairs)
        self.assertIn((".env", "secret-assignment"), pairs)
        self.assertIn(("certs/client.p12", "sensitive-file"), pairs)
        self.assertIn(("notes/leak.md", "aws-access-key"), pairs)
        self.assertIn((".ssh/config", "sensitive-dir"), pairs)
        self.assertFalse(any(f.path == "notes/clean.md" for f in found))

    def test_clean_vault(self):
        v = make_vault({"a.md": "hello\n"})
        self.assertEqual(scan_vault(v), [])


class RedactTests(unittest.TestCase):
    def test_redacts_values_keeps_keys(self):
        text = "DEMO_API_KEY=placeholder_demo_value_123456\n" + fake_private_key_header() + "\nplain\n"
        out, n = redact(text)
        self.assertEqual(n, 2)
        self.assertIn("DEMO_API_KEY=[REDACTED]", out)
        self.assertNotIn("placeholder_demo_value_123456", out)
        self.assertNotIn("PRIVATE", out)
        self.assertTrue(out.endswith("plain\n"))

    def test_no_change_when_clean(self):
        self.assertEqual(redact("hello world\n"), ("hello world\n", 0))


if __name__ == "__main__":
    unittest.main()
