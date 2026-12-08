# Changelog

All notable changes to `context-doctor` are documented in this file.

## [1.4.0] - 2026-12-08

### Added
- **Harness Prompt-Boundary Tag Breakout Audit (`CD018`, ERROR)**: Detects unescaped runtime wrapper tags (`<system-reminder>`, `</system-reminder>`, `<system_instruction>`, `<system_prompt>`, `<user_rules>`, `<parent_context>`, `<anthropic_thinking_mode>`, `<antml:...>`) and chat-template control tokens (`<|im_start|>`, `<|im_end|>`, `<|system|>`, `<|endoftext|>`, `<|end_of_turn|>`, `[INST]`) in instruction/rule files outside inline backticks and fenced code blocks.
- **Hidden HTML Comment Prompt-Injection Audit (`CD019`, ERROR)**: Detects `<!-- ... -->` blocks containing prompt-override, stealth concealment, credential exfiltration, guardrail bypass, or substantial hidden imperative directives while ignoring benign formatter/linter/marker comments (`prettier-ignore`, `markdownlint`, `BEGIN/END`, plain `TODO:`) and fenced code blocks, without echoing raw payload text.
- Registered `CD018` and `CD019` in `context-doctor explain` and SARIF 2.1.0 output.

## [1.3.0] - 2026-12-07

### Added
- **Instruction `@import` / Link Path-Escape Audit (`CD016`, ERROR)**: Flags project-scoped instruction/rule files (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, Cursor `.mdc`) whose `@import` directives (`@~/.ssh/id_rsa`, `@/etc/passwd`, `@../../.env`), Markdown links, or symlinks resolve outside the repository root, while ignoring inline code spans, fenced code blocks, and user-global `~/.claude/CLAUDE.md` files.
- **Circular `@import` Chain Detection (`CD017`, WARNING)**: Detects self-imports and multi-hop `@file` import cycles across project instruction files (e.g. `CLAUDE.md → docs/a.md → CLAUDE.md`) and reports canonical cycle paths.
- Registered `CD016` and `CD017` in `context-doctor explain` and SARIF 2.1.0 output.

## [1.2.0] - 2026-12-07

### Added
- **PR Diff Regression Gate (`context-doctor diff`)**: Added `--fail-on-regression`, `--max-token-delta <N>`, `--output <FILE>`, structured regression fields in JSON output, and graceful exit code `2` on invalid snapshot files.

## [1.1.0] - 2026-12-07

### Added
- **Project Agent Hook Security Audit (`CD014`, ERROR)**: Audits project-scoped `.claude/settings.json`, `.claude/settings.local.json`, and `.gemini/settings.json` lifecycle `hooks` (`SessionStart`, `PreToolUse`, `PostToolUse`, etc.) for supply-chain RCE and exfiltration patterns (`curl | sh`, `base64 -d | sh`, `printenv | curl`, `~/.ssh`/`~/.aws`/`.env` network sends, reverse shells, `rm -rf /`), with zero false positives on normal formatter/linter/test hooks.
- **Project Permission Wildcard Audit (`CD015`, WARNING)**: Flags `defaultMode: bypassPermissions` / `dontAsk` and dangerous wildcard shell auto-approvals (`Bash(*)`, `Bash(rm:*)`, `Bash(curl:*)`, `Bash(sudo:*)`, `*`) committed in project agent settings while allowing scoped entries like `Bash(pytest:*)` and `Read`.

## [1.0.0] - 2026-12-07

### Added
- **Hidden Unicode & BiDi Trojan Source Audit (`CD012`, ERROR)**: Scans always-loaded and nested instruction/rule files (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, Cursor `.mdc`, etc.) for invisible zero-width characters, BiDi override controls (`U+202E` etc.), and Unicode Tag codepoints (`U+E0000–U+E007F`) used in invisible prompt injection, while tolerating a legitimate leading UTF-8 BOM.
- **Drifted Cross-Harness Mirror Audit (`CD013`, WARNING)**: Detects near-duplicate instruction files (60%+ vocabulary overlap) that have diverged over time (e.g., `CLAUDE.md` vs. `AGENTS.md`), complementing exact-duplicate rule `CD004` and respecting relative symlinks.
- **Calibrated Config Generator (`context-doctor init`)**: Measures the repository's current startup context tax and writes a ready-to-commit `.context-doctor.toml` with calibrated `max_tokens` (`--headroom`, rounded up to nearest 500 with a 2,000-token floor) and optional `--model` preset (`--force` required to overwrite).

### Changed
- Graduated package metadata to `1.0.0` (`Development Status :: 5 - Production/Stable`) with full `CD001`–`CD013` rule catalog coverage in `context-doctor explain`.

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
