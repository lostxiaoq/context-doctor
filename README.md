# context-doctor

[![CI](https://github.com/lostxiaoq/context-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/lostxiaoq/context-doctor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

**Find out why your AI coding agent burns 25,000+ tokens before you even type "hello".**

![context-doctor terminal demo](assets/demo.svg)

`context-doctor` is a zero-dependency, read-only CLI and Python library that audits the hidden **startup context tax** across AI coding agent setups — `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, Cursor `.mdc` rules, Copilot instructions, Agent Skills (`SKILL.md`), and MCP server configurations.

## Why?

Every time you open a coding session in Claude Code, Codex, Cursor, Gemini CLI, or Antigravity, your agent quietly injects:

1. **Always-loaded instructions & rules** (`CLAUDE.md`, `AGENTS.md`, `.cursor/rules/*.mdc`, ...)
2. **Skill frontmatter descriptions** (`SKILL.md` metadata is injected on *every* turn even when unused)
3. **Active MCP tool schemas** (a single heavy MCP server can consume 4,000–10,000 tokens of JSON schemas before turn 1)

This silently shrinks your usable context window, degrades instruction-following accuracy, and multiplies prompt-cache bills. `context-doctor` gives you an instant X-ray, a health grade, actionable diet fixes, and a CI gate to stop context bloat in PRs.

### Real-World Field Scan (14 Open-Source AI Agent & MCP Repos)

Running `context-doctor scan` offline across 14 popular open-source AI agent & MCP repositories (2026-12) immediately surfaced substantial hidden startup overhead:

| Repository | Always-Loaded Startup Tokens | Key Finding |
| :--- | :---: | :--- |
| `deepcoldy/botmux` | **~11,185 tok** | `CLAUDE.md` alone consumes ~11,185 tokens on every session start (`CD001`) |
| `kirodotdev/KiroCrew` | **~11,029 tok** | `AGENTS.md` ~10,920 tok (`CD001`) + nested `website/AGENTS.md` ~3,268 tok (`CD009`) |
| `doobidoo/mcp-memory-service` | **~9,846 tok** | `CLAUDE.md` ~7,307 tok (337 lines) on every startup (`CD001`) |
| `bytebase/dbhub` | **~7,166 tok** | `CLAUDE.md` ~6,632 tok (239 lines) on every startup (`CD001`) |
| `reticlehq/reticle` | **~3,387 tok** | `AGENTS.md` ~3,299 tok at startup (`CD001` warning) |
| `liaohch3/claude-tap` | **~3,147 tok** | Clean Grade **A** |
| `awslabs/cli-agent-orchestrator` | **~402 tok** | Clean Grade **A** (lean root instructions, heavy context deferred to skills) |

## Features

- **Zero required runtime dependencies** — pure Python 3.10+ stdlib (optional `tiktoken` extra for exact `cl100k_base` BPE counts)
- **Multi-harness discovery** — Claude Code, Codex, Cursor (`.mdc` `alwaysApply` & `globs`-aware), Gemini CLI, GitHub Copilot, Windsurf, Cline, and Antigravity
- **Startup vs. lazy-loaded separation** — distinguishes `SKILL.md` frontmatter (always loaded) from skill bodies (lazy loaded)
- **Privacy & secret-safe by design** — read-only; never reads or prints MCP `env` values, auth headers, or URL credentials, and flags accidental plaintext API keys in instruction files by line number only (`CD007`)
- **Actionable diagnostics (`CD001`–`CD023`)** — catches oversized files, MCP server sprawl, duplicate (`CD004`) and drifted cross-harness (`CD013`) `CLAUDE.md`/`AGENTS.md` mirrors, bloated skill descriptions, pasted code blocks, plaintext keys in instructions (`CD007`) and project `.mcp.json` (`CD010`), cleartext remote `http://` MCP URLs (`CD020`), unpinned `npx`/`bunx`/`pnpx`/`uvx`/`pipx` MCP package runners (`CD021`), Markdown image exfiltration beacons & unsafe link schemes (`CD022`), runtime/linker injection & TLS bypass env vars in project MCP/agent settings (`CD023`), hidden Unicode / BiDi Trojan Source smuggling (`CD012`), malicious `.claude/settings.json` / `.gemini/settings.json` shell hooks (`CD014`) and wildcard `Bash(*)` / `bypassPermissions` auto-approvals (`CD015`), escaping `@import` / Markdown links (`CD016`), circular `@import` chains (`CD017`), harness prompt-boundary tag breakout (`CD018`), hidden HTML comment prompt injection (`CD019`), duplicate cross-harness skills, oversized monorepo nested instructions (`CD009`), and stale/broken `@file` imports & relative links (`CD011`)
- **Monorepo nested instruction discovery** — bounded, pruned discovery of subdirectory `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` files (tracked as lazy/on-demand context and audited by `CD009`; opt out with `--no-nested`)
- **Opt-in live MCP probing (`--probe-mcp`) & offline schema measurement (`--mcp-schema`)** — probe both local **stdio** and remote **Streamable HTTP / SSE** MCP servers via JSON-RPC `tools/list` (with `${ENV_VAR}` header expansion & URL redaction) to measure exact schema tokens and surface the heaviest tools per server
- **Multi-repo workspace leaderboard (`context-doctor workspace`)** — scan all child repositories under a parent workspace directory and rank them by startup token tax, MCP count, and error count (terminal, JSON, or Markdown)
- **Section-level Markdown token profiler (`context-doctor profile`)** — break down `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, and rule files heading-by-heading with token flame-bars, exact line ranges, and fenced code-block shares (works on an entire repo or a single file)
- **Reusable GitHub Action (`uses: lostxiaoq/context-doctor@v1.6.0`) & native `pre-commit` hook** — drop-in PR budget gate with `$GITHUB_STEP_SUMMARY` reports, step outputs, and local pre-commit protection
- **Interactive offline HTML X-Ray dashboard (`--format html --output report.html`)**, **SARIF 2.1.0 (`--format sarif`)**, **README badges (`context-doctor badge`)**, & **built-in rule docs (`context-doctor explain`)** — explore startup tokens, filter diagnostics, and search MCP/skill inventory in any browser with zero external assets
- **PR regression diff gate (`context-doctor diff --fail-on-regression --max-token-delta 500`) & dedup planner (`context-doctor fix-plan`)** — block new diagnostics or context bloat across PRs, write Markdown/JSON diffs via `--output`, and generate safe symlink commands to deduplicate instructions/skills
- **Repo config (`context-doctor init` → `.context-doctor.toml` / `[tool.context-doctor]`)** — auto-calibrate `max_tokens`, `window_tokens`, `price_per_m`, `scan_nested`, `ignore_rules`, and `ignore_paths` once for your team

## Quick Start

```bash
# Run immediately with zero install via uvx (works today, zero dependencies)
uvx --from git+https://github.com/lostxiaoq/context-doctor.git context-doctor scan .

# Or install directly from GitHub
pip install git+https://github.com/lostxiaoq/context-doctor.git

# Audit the current repo + your global user configs (~/.claude, ~/.codex, ~/.cursor, ~/.gemini)
context-doctor scan . --global

# Opt-in: probe local stdio & remote Streamable HTTP/SSE MCP servers via tools/list
context-doctor scan . --probe-mcp --probe-timeout 8

# Pinpoint which Markdown headings inside CLAUDE.md/AGENTS.md eat the most tokens
context-doctor profile . --top 10
context-doctor profile CLAUDE.md --format markdown

# Audit all child repositories in a workspace and rank by startup context tax
context-doctor workspace ~/projects --format markdown --fail-on-error

# Or measure exact tokens from a saved tools/list JSON file (offline / CI friendly)
context-doctor scan . --mcp-schema github=tools_list.json

# Output JSON, GitHub PR Markdown, SARIF 2.1.0, or an interactive single-file HTML dashboard
context-doctor scan . --format json
context-doctor scan . --format markdown
context-doctor scan . --format sarif --output context-doctor.sarif
context-doctor scan . --global --format html --output context-report.html

# Generate a shields.io endpoint JSON or standalone SVG health badge
context-doctor badge . --format json
context-doctor badge . --format svg --output context-badge.svg

# Enforce a startup token budget in CI (exits 1 if exceeded)
context-doctor check . --max-tokens 8000 --fail-on-error

# Compare two saved JSON snapshots and fail CI on new diagnostics or >500 token growth
context-doctor scan . --format json > before.json
context-doctor scan . --format json > after.json
context-doctor diff before.json after.json --format markdown --max-token-delta 500 --fail-on-regression --output diff.md

# Print read-only symlink commands to consolidate duplicate instructions/skills (or safely --apply)
context-doctor fix-plan . --global
context-doctor fix-plan . --apply

# Use a built-in frontier model preset for accurate window & cost estimates
context-doctor scan . --model claude-opus

# Inspect all diagnostic rules or get details for a specific rule code
context-doctor explain
context-doctor explain CD010

# Generate a calibrated .context-doctor.toml from your repo's current startup budget
context-doctor init . --headroom 15 --model claude-sonnet

# Print a ready-to-use GitHub Actions workflow
context-doctor init-ci
```

### GitHub Actions (Drop-In Reusable Action)

```yaml
- uses: actions/checkout@v4
- uses: lostxiaoq/context-doctor@v1.6.0
  with:
    max-tokens: 8000
    fail-on-error: true
```

### `pre-commit` Hook

```yaml
repos:
  - repo: https://github.com/lostxiaoq/context-doctor
    rev: v1.6.0
    hooks:
      - id: context-doctor
        args: ["--max-tokens", "8000", "--fail-on-error"]
```

### Configuration (`.context-doctor.toml` or `pyproject.toml`)

```toml
# .context-doctor.toml (or under [tool.context-doctor] in pyproject.toml)
max_tokens = 8000
window_tokens = 200000
ignore_rules = ["CD006"]
ignore_paths = ["docs/*"]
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
| `CD008` | Warning | Duplicate skill (`SKILL.md`) installed across multiple harness directories |
| `CD009` | Warning / Error | Nested monorepo instruction file (`packages/*/CLAUDE.md` etc.) exceeds 2,500 / 5,000 tokens |
| `CD010` | Error | Possible plaintext secret hardcoded in a project MCP config (`.mcp.json`, etc.; value never printed) |
| `CD011` | Warning | Broken `@file` import or relative Markdown doc link inside an instruction/rule file |
| `CD012` | Error | Hidden zero-width, BiDi Trojan Source (`U+202E`), or Unicode Tag characters in an instruction/rule file |
| `CD013` | Warning | Drifted cross-harness instruction mirrors (e.g. `CLAUDE.md` & `AGENTS.md` with 60–99% vocabulary overlap) |
| `CD014` | Error | High-risk shell hook (`curl \| sh`, reverse shell, credential exfil) in project `.claude/settings.json` or `.gemini/settings.json` |
| `CD015` | Warning | Overly permissive `bypassPermissions` or wildcard `Bash(*)` / `Bash(rm:*)` auto-approval in project agent settings |
| `CD016` | Error | Project `@import` directive, Markdown link, or symlink resolving outside the repository root (host-file prompt exfiltration vector) |
| `CD017` | Warning | Circular `@import` chain across instruction/rule files (self-import or multi-hop cycle) |
| `CD018` | Error | Unescaped harness prompt-boundary tags (`<system-reminder>`, `<user_rules>`) or model control tokens (`<\|im_start\|>`, `[INST]`) outside code |
| `CD019` | Error | Hidden prompt-injection, stealth, exfiltration, or imperative agent directives inside HTML comments (`<!-- ... -->`) |
| `CD020` | Error | Cleartext remote `http://` MCP server URL in project-scoped MCP config (non-localhost; redacts query/credentials) |
| `CD021` | Warning | Unpinned remote package runner (`npx`, `bunx`, `pnpx`, `uvx`, `uv tool run`, `pipx run`) in project-scoped MCP config |
| `CD022` | Error | External Markdown/HTML image exfiltration beacon (`$VAR`, `{{...}}`, `?token=`/`?secret=`) or unsafe executable link scheme (`javascript:`, `vbscript:`, `data:text/html`) in instruction/rule files |
| `CD023` | Error | Runtime/linker injection (`LD_PRELOAD`, `DYLD_INSERT_LIBRARIES`, `PYTHONSTARTUP`, `BASH_ENV`, `NODE_OPTIONS` preload/eval) or TLS bypass env var (`NODE_TLS_REJECT_UNAUTHORIZED=0`, `GIT_SSL_NO_VERIFY=true`, etc.) in project MCP or agent settings |

## Python Library API

```python
from context_doctor import scan_project

report = scan_project(".", include_global=False, window_tokens=200_000)
print(report.grade, report.total_startup_tokens, report.window_utilization_pct)
for d in report.diagnostics:
    print(d.code, d.severity.value, d.title)
```

## Companion Tools

- **[`mcp-vet`](https://github.com/lostxiaoq/mcp-vet)** — Zero-dependency TypeScript linter, security auditor, & auto-fixer (`go vet` for MCP servers) that validates MCP tool schemas (`MV001`–`MV016`, incl. OpenAI Strict Mode & Tool Poisoning), locks tool definitions with SHA-256 against rug-pulls, probes stdio & Streamable HTTP/SSE endpoints, and diffs breaking schema changes in CI.
- **[`skill-vet`](https://github.com/lostxiaoq/skill-vet)** — Zero-dependency Python security scanner, auto-fixer, & integrity lockfile tool for Agent Skills (`SKILL.md` & bundled scripts), catching hidden Unicode/BiDi Trojan Source, supply-chain shell risks, plaintext secrets, broken links, and trigger overlap (`SV001`–`SV010`).

## License

MIT — see [LICENSE](LICENSE).
