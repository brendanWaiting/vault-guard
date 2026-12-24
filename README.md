# vault-guard

Small command-line checks for Obsidian vaults that AI coding agents (Claude Code, Codex, Cursor) can read.

When an agent is pointed at a vault, three things tend to go wrong:

- **Messy notes.** Broken frontmatter, missing `tags`/`title`, `[[links]]` to notes that were renamed, two notes with the same name. Agents follow these links and get lost or create duplicates.
- **Leaked secrets.** A pasted `.env`, an API key in a daily note, a signing certificate dropped into an attachments folder. Whatever the agent reads can end up in a prompt, a log, or a commit.
- **Too much context.** You want "my notes tagged #project" as one clean file to hand to a model, not the whole vault.

`vault-guard` handles all three with four commands. It is pure Python (3.10+) with **zero runtime dependencies**.

## Install

```bash
pip install git+https://github.com/brendanWaiting/vault-guard.git
# or, from a clone:
pip install .
vault-guard --version
```

Without installing, run it straight from a checkout:

```bash
PYTHONPATH=src python -m vault_guard --help
```

## Commands

| Command | What it does | Exit code |
| --- | --- | --- |
| `lint <vault>` | Frontmatter syntax, required fields, broken wikilinks, duplicate titles | `1` if any issue |
| `scan <vault>` | Secret patterns and sensitive filenames (values always masked) | `1` if any finding |
| `ignore <vault>` | Create/refresh a managed block in `.cursorignore` and `.claudeignore` | `0` |
| `export <vault>` | Bundle selected notes into one redacted Markdown file for AI context | `0` |

Exit code `2` means a usage error (bad path, unknown option).

The examples below run against [`examples/sample-vault`](examples/sample-vault).

### lint

Checks:

- YAML frontmatter syntax: unclosed `---`, lines that are not `key: value`, unterminated quotes or inline lists, duplicate keys, tab indentation.
- Required fields with `--require-fields title,tags` (a field that is present but empty counts as missing).
- Broken `[[wikilinks]]`, including `[[note|alias]]`, `[[note#heading]]`, `[[note#heading|alias]]`, `![[embeds]]` and folder paths. Links inside code fences or inline code are ignored.
- Duplicate note titles (file name, or the frontmatter `title`), compared case-insensitively.

```text
$ vault-guard lint examples/sample-vault --require-fields title,tags
Archive/Reading List.md:1: duplicate-title: title 'Reading List' is also used by Reading List.md
Draft.md:3: frontmatter-syntax: unterminated inline list (missing ']') (key 'tags')
Home.md:13: broken-wikilink: [[Old Plan]] does not resolve to a note or file
Projects/vault-guard.md:16: broken-wikilink: [[Secrets Handling]] does not resolve to a note or file
Reading List.md:1: duplicate-title: title 'Reading List' is also used by Archive/Reading List.md
Checked 6 notes, 5 issues.
$ echo $?
1
```

Add `--json` for `{notes_checked, issue_count, issues: [{path, line, rule, message}]}`.

### scan

Looks for:

- Provider key formats: OpenAI/Anthropic-style `sk-` keys, GitHub tokens, AWS access key IDs, Google API keys, Slack tokens, Stripe live keys.
- PEM private key headers.
- Generic assignments such as `API_KEY=...`, `SECRET: ...`, `TOKEN=...`, `PASSWORD=...`.
- Sensitive filenames: `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.keystore`, `*.jks`, `*.mobileprovision`, SSH private keys, and files under `.ssh/`, `.aws/`, `.gnupg/`.

Matched values are masked in every output mode, text or JSON:

```text
$ vault-guard scan examples/sample-vault
.env: sensitive-file: sensitive file should not live in a shared vault
.env:1: secret-assignment: secret-looking assignment to 'OPENAI_API_KEY' [plac************]
Daily/2026-12-20.md:11: secret-assignment: secret-looking assignment to 'DEMO_API_KEY' [plac************]
Found 3 potential secret or sensitive files.
```

Pattern matching is heuristic. Treat a clean scan as "nothing obvious found", not as proof.

### ignore

Writes a managed block delimited by `# >>> vault-guard >>>` and `# <<< vault-guard <<<`. Rules you wrote outside the block are kept as they are. Running it again changes nothing; if a later version ships new patterns, only the inside of the block is refreshed.

```text
$ vault-guard ignore examples/sample-vault --dry-run
would create: .cursorignore
  | # >>> vault-guard >>>
  | # Secrets and credentials
  | .env
  | .env.*
  | *.pem
  | *.key
  | *.p12
  | *.pfx
  | *.keystore
  | *.jks
  | *.mobileprovision
  | **/id_rsa
  | **/id_ed25519
  | **/.ssh/
  | **/.aws/
  | **/credentials.json
  | **/service-account*.json
  | 
  | # Local app state and trash (noisy, sometimes contains cached secrets)
  | .obsidian/plugins/*/data.json
  | .trash/
  | # <<< vault-guard <<<
would create: .claudeignore
  | # >>> vault-guard >>>
  | # Secrets and credentials
  | .env
  | .env.*
  | *.pem
  | *.key
  | *.p12
  | *.pfx
  | *.keystore
  | *.jks
  | *.mobileprovision
  | **/id_rsa
  | **/id_ed25519
  | **/.ssh/
  | **/.aws/
  | **/credentials.json
  | **/service-account*.json
  | 
  | # Local app state and trash (noisy, sometimes contains cached secrets)
  | .obsidian/plugins/*/data.json
  | .trash/
  | # <<< vault-guard <<<
```

Use `--targets cursor` or `--targets claude` to write only one file. Drop `--dry-run` to write.

### export

Collects Markdown notes into one bundle, with a `<!-- source: path -->` marker before each note. It skips hidden files/folders, sensitive filenames, and anything matched by `.gitignore`, `.vaultignore`, `.cursorignore` or `.claudeignore` in the vault root. Any secret it detects is replaced with `[REDACTED]`.

```text
$ vault-guard export examples/sample-vault --tag ai
# Vault export (2 notes, tag=ai)

<!-- source: Projects/vault-guard.md -->
---
title: vault-guard
tags:
  - project
  - ai
status: active
---

# vault-guard

A small CLI for Obsidian vaults used with AI coding agents. See [[Home]].

## Ideas

- Respect `.cursorignore` when exporting context.
- Redact secrets before notes leave the vault: see [[Secrets Handling#Rules]].

---

<!-- source: Reading List.md -->
---
title: Reading List
tags: [reading, ai]
---

# Reading List

## Books

- The Pragmatic Programmer

Back to [[Home#Home]].
```

```text
# summary is printed to stderr
Exported 2 notes, 537 chars, 0 redactions, 0 skipped.
```

Options:

- `--tag <tag>`: match frontmatter `tags` (inline or block list, comma-separated) and inline `#tags`. Case-insensitive; `#ai/agents` matches only that nested tag.
- `--path <subdir>`: only notes under a subdirectory.
- `--max-chars <n>`: character budget. Whole notes are kept in path order until the next one would not fit; if there is enough room left, the next note is truncated with a marker.
- `--out <file>`: write to a file instead of stdout. The summary line always goes to stderr.

```text
$ vault-guard export examples/sample-vault --max-chars 600 > /dev/null
Exported 3 notes, 517 chars, 1 redaction, 0 skipped, truncated (3 notes omitted for budget).
```

## Use in CI or a pre-commit hook

```bash
vault-guard lint ~/vault --require-fields title,tags && vault-guard scan ~/vault
```

## Limitations

- The frontmatter parser covers the YAML subset Obsidian users normally write (scalars, lists, simple nested maps). Anchors, block scalars (`|`, `>`) and flow mappings are reported as issues rather than interpreted.
- Wikilink resolution is by note name or path; it does not read Obsidian's own settings.
- `scan` cannot detect every secret format, and generic assignment rules can flag harmless placeholders.

## Development

```bash
git clone https://github.com/brendanWaiting/vault-guard.git
cd vault-guard
PYTHONPATH=src python -m unittest discover -s tests -v
```

Test fixtures that look like credentials are assembled at runtime by string concatenation, and the sample vault only contains placeholder values, so the repository stays clear of secret scanners.

## License

[MIT](LICENSE) © 2026 brendanWaiting
