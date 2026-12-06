# context-doctor

**Find out why your AI coding agent burns 25,000+ tokens before you even type "hello".**

`context-doctor` is a zero-dependency, read-only CLI and Python library that audits the hidden **startup context tax** across AI coding agent setups — `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, Cursor `.mdc` rules, Copilot instructions, Agent Skills (`SKILL.md`), and MCP server configurations.

## Why?

Every time you open a coding session in Claude Code, Codex, Cursor, Gemini CLI, or Antigravity, your agent quietly injects:

1. **Always-loaded instructions & rules** (`CLAUDE.md`, `AGENTS.md`, `.cursor/rules/*.mdc`, ...)
2. **Skill frontmatter descriptions** (`SKILL.md` metadata is injected on *every* turn even when unused)
3. **Active MCP tool schemas** (a single heavy MCP server can consume 4,000–10,000 tokens of JSON schemas before turn 1)

This silently shrinks your usable context window, degrades instruction-following accuracy, and multiplies prompt-cache bills. `context-doctor` gives you an instant X-ray, a health grade, actionable diet fixes, and a CI gate to stop context bloat in PRs.

## Features

- **Zero required runtime dependencies** — pure Python 3.10+ stdlib (optional `tiktoken` extra for exact `cl100k_base` BPE counts)
- **Multi-harness discovery** — Claude Code, Codex, Cursor (`.mdc` `alwaysApply` & `globs`-aware), Gemini CLI, GitHub Copilot, Windsurf, Cline, and Antigravity
- **Startup vs. lazy-loaded separation** — distinguishes `SKILL.md` frontmatter (always loaded) from skill bodies (lazy loaded)
- **Privacy & secret-safe by design** — read-only; never reads or prints MCP `env` values, auth headers, or URL credentials, and flags accidental plaintext API keys in instruction files by line number only (`CD007`)
- **Actionable diagnostics (`CD001`–`CD007`)** — catches oversized files, MCP server sprawl, duplicate `CLAUDE.md`/`AGENTS.md` copies, bloated skill descriptions, and pasted code blocks
- **CI budget gate** — `context-doctor check --max-tokens 8000` with `--format markdown` for PR comments

## Quick Start

```bash
# Run directly with uvx (no install needed once published)
uvx context-doctor

# Audit the current repo + your global user configs (~/.claude, ~/.codex, ~/.cursor, ~/.gemini)
context-doctor scan . --global

# Output JSON or a GitHub PR Markdown table
context-doctor scan . --format json
context-doctor scan . --format markdown

# Enforce a startup token budget in CI (exits 1 if exceeded)
context-doctor check . --max-tokens 8000 --fail-on-error

# Print a ready-to-use GitHub Actions workflow
context-doctor init-ci
```

### Local Development Install

```bash
git clone https://github.com/lostxiaoq/context-doctor.git
cd context-doctor
uv pip install -e ".[dev]"
pytest
```

## Diagnostic Rules

| Code | Severity | What it catches |
|---|---|---|
| `CD001` | Warning / Error | Always-loaded instruction file exceeds 2,500 / 5,000 tokens |
| `CD002` | Warning / Error | Total startup context tax exceeds 15k / 30k tokens (or 7.5% / 15% of window) |
| `CD003` | Warning / Error | 6+ active MCP servers injecting heavy tool schema overhead |
| `CD004` | Warning | Identical instruction content duplicated across files (e.g. `CLAUDE.md` & `AGENTS.md`) |
| `CD005` | Warning | Verbose `SKILL.md` frontmatter `description` (>= 120 tokens loaded on every turn) |
| `CD006` | Info | 80+ lines of fenced code blocks embedded in always-loaded instructions |
| `CD007` | Error | Possible plaintext API key / token inside an instruction file (value never printed) |

## Python Library API

```python
from context_doctor import scan_project

report = scan_project(".", include_global=False, window_tokens=200_000)
print(report.grade, report.total_startup_tokens, report.window_utilization_pct)
for d in report.diagnostics:
    print(d.code, d.severity.value, d.title)
```

## License

MIT — see [LICENSE](LICENSE).
