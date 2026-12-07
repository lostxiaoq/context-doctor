# Changelog

All notable changes to `context-doctor` are documented in this file.

## [0.9.0] - 2026-12-07

### Added
- **Section-Level Markdown Token Profiler (`context-doctor profile`)**: Breaks down `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, and rule files heading-by-heading (tracking YAML frontmatter and ignoring `#` comments inside fenced code blocks) with Unicode flame-bars, exact line ranges (`file:Lstart-Lend`), total/per-file token shares, and fenced code-block percentages (`[code XX%]`) plus extraction tips. Supports whole directories or single files, `--top`, `--min-tokens`, `--format terminal|json|markdown`, and `--output FILE`.

## [0.8.0] - 2026-12-06

### Added
- **Broken `@import` & Relative Link Audit (`CD011`)**: Detects stale `@file` imports (such as `@AGENTS.md` or `@docs/arch.md`) and broken relative Markdown links inside `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, Cursor rules, and nested instructions (ignoring fenced code blocks and URLs).
- **Safe Opt-in Symlink Deduplication (`context-doctor fix-plan --apply`)**: Re-verifies content hashes before atomically replacing duplicate instruction files with portable relative symlinks (never deletes skill directories).
- **Built-in Model Presets (`--model`)**: Presets for `claude-sonnet`, `claude-opus`, `claude-haiku`, `gpt-5`, and `gemini-pro` setting context window and per-1M input token pricing automatically.

## [0.7.0] - 2026-12-06

### Added
- **Interactive Offline HTML X-Ray Dashboard (`--format html`)**: Renders a self-contained single-file HTML report (zero CDN dependencies, dark/light toggle, SVG radial health gauge, stacked token breakdown bar, severity-filterable diagnostics, and searchable inventory tabs for always-loaded files, active MCP servers, skills, and nested monorepo instructions) with XSS-safe HTML and `<script>` escaping.
- **Direct Output File Flag (`--output FILE`)**: Added `--output` to `scan` and `check` for cleanly writing HTML, SARIF, JSON, or Markdown artifacts without shell redirection.

## [0.6.0] - 2026-12-06

### Added
- **Streamable HTTP / SSE remote MCP probing (`probe_http_mcp`)**: `--probe-mcp` now also probes remote `http` and `sse` MCP servers over Python stdlib `urllib.request`, supporting both `application/json` and `text/event-stream` responses, `mcp-session-id` header tracking, request-time `${ENV_VAR}` header expansion, and strict credential/URL redaction.
- **Multi-repository workspace audit (`context-doctor workspace`)**: Scans immediate child repositories under a workspace directory and prints a comparative startup-budget leaderboard in terminal, JSON, or Markdown formats (with `--include-empty` and `--fail-on-error`).

## [0.5.0] - 2026-12-06

### Added
- **Project MCP secret audit (`CD010`)**: Secret-safe detection of literal credentials inside project-level MCP configs (`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`, `.gemini/settings.json`), reporting only file path, server name, and key name without ever printing secret values.
- **Built-in rule catalog (`context-doctor explain [CODE]`)**: Inspect all diagnostic rules (`CD001`–`CD010`) or get detailed remediation guides directly in the terminal.
- **Native `pre-commit` hook (`.pre-commit-hooks.yaml`)**: Enforce context budgets and secret checks locally before committing changes to `CLAUDE.md`, `AGENTS.md`, skills, or `.mcp.json`.
- **Documentation & Showcase**: Added `CONTRIBUTING.md`, `CHANGELOG.md`, and `assets/demo.svg`.

## [0.4.0] - 2026-12-06

### Added
- Monorepo nested instruction discovery (`packages/*/CLAUDE.md`, `AGENTS.md`, `GEMINI.md`) with pruned/bounded traversal, `--no-nested` opt-out, and diagnostic rule `CD009`.
- SARIF 2.1.0 renderer (`--format sarif`) for GitHub Code Scanning.
- Health badge generator (`context-doctor badge --format json|svg`).
- PyPI Trusted Publishing OIDC workflow (`.github/workflows/publish.yml`).

## [0.3.0] - 2026-12-06

### Added
- Reusable composite GitHub Action (`action.yml`) writing `$GITHUB_STEP_SUMMARY` and step outputs (`total-tokens`, `grade`, `health-score`).
- Snapshot comparison (`context-doctor diff before.json after.json`) and read-only symlink planner (`context-doctor fix-plan`).
- Repository-level TOML configuration (`.context-doctor.toml` / `[tool.context-doctor]`).

## [0.2.0] - 2026-12-06

### Added
- Opt-in live stdio MCP JSON-RPC `tools/list` schema prober (`--probe-mcp`) and offline `--mcp-schema NAME=PATH`.
- Aggregated duplicate cross-harness skill detection (`CD008`) and `--fail-on-warning`.

## [0.1.0] - 2026-12-06

### Added
- Initial zero-dependency Python 3.10+ CLI and library auditing startup context overhead across Claude Code, Codex, Cursor, Gemini CLI, Copilot, Windsurf, Cline, and Antigravity (`CD001`–`CD007`).
