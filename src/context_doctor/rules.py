"""Canonical metadata catalog for context-doctor diagnostic rules (CD001–CD023)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleSpec:
    """Documentation metadata for a single diagnostic rule."""

    code: str
    default_severity: str
    title: str
    summary: str
    why: str
    remediation: str


RULE_CATALOG: tuple[RuleSpec, ...] = (
    RuleSpec(
        code="CD001",
        default_severity="warning / error",
        title="Oversized always-loaded instruction file",
        summary=(
            "Always-loaded instruction/rule file exceeds 2,500 (warning) or 5,000 (error) tokens."
        ),
        why=(
            "Root instruction files (CLAUDE.md, AGENTS.md, GEMINI.md, .cursorrules) are injected "
            "into every session before turn 1, reducing usable context and instruction adherence."
        ),
        remediation=(
            "Keep root instructions concise (~1,000–2,000 tokens). Move deep reference docs into "
            "linked files, path-scoped .mdc rules, or lazy-loaded SKILL.md skills."
        ),
    ),
    RuleSpec(
        code="CD002",
        default_severity="warning / error",
        title="Elevated or heavy startup context tax",
        summary=(
            "Total startup overhead exceeds 15k/30k tokens (or 7.5%/15% of the context window)."
        ),
        why=(
            "Combined instructions, skill frontmatter, and MCP tool schemas quietly multiply "
            "prompt-cache costs and trigger earlier compaction."
        ),
        remediation=(
            "Run `context-doctor scan . --global` to identify the top contributors, disable unused "
            "MCP servers, and trim redundant root instructions."
        ),
    ),
    RuleSpec(
        code="CD003",
        default_severity="warning / error",
        title="MCP server sprawl",
        summary="6+ (warning) or 10+ (error) active MCP servers configured simultaneously.",
        why=(
            "Every enabled MCP server registers its full JSON tool schemas at session startup; "
            "a single large server can consume 4,000–10,000 tokens."
        ),
        remediation=(
            "Disable rarely used global MCP servers, scope project-specific servers to .mcp.json, "
            "or enable tool allowlists / lazy tool loading where supported."
        ),
    ),
    RuleSpec(
        code="CD004",
        default_severity="warning",
        title="Duplicate instruction files",
        summary="Two or more always-loaded instruction files share identical normalized content.",
        why=(
            "Copying CLAUDE.md into AGENTS.md and GEMINI.md doubles or triples startup tokens in "
            "multi-harness environments and causes drift."
        ),
        remediation=(
            "Run `context-doctor fix-plan` to generate read-only symlink commands pointing to one "
            "canonical file (such as AGENTS.md)."
        ),
    ),
    RuleSpec(
        code="CD005",
        default_severity="warning",
        title="Verbose skill frontmatter descriptions",
        summary="One or more SKILL.md files have a frontmatter `description` >= 120 tokens.",
        why=(
            "Skill bodies are lazy-loaded, but frontmatter descriptions are injected on every turn "
            "even when the skill is never triggered."
        ),
        remediation=(
            "Keep `description` to 1–2 concise trigger sentences (~30–60 tokens) and move detailed "
            "steps into the Markdown body."
        ),
    ),
    RuleSpec(
        code="CD006",
        default_severity="info",
        title="Large fenced code blocks in startup instructions",
        summary="An always-loaded instruction file embeds >= 80 lines inside fenced code blocks.",
        why=(
            "Long pasted code examples bloat every turn and frequently go stale compared to the "
            "real source files in the repository."
        ),
        remediation=(
            "Replace large inline snippets with a short pointer to the real file path or example."
        ),
    ),
    RuleSpec(
        code="CD007",
        default_severity="error",
        title="Possible plaintext secret in instruction file",
        summary="An instruction/rule file matched a known API key, token, or private key pattern.",
        why=(
            "Credentials inside CLAUDE.md/AGENTS.md risk accidental git leaks and get transmitted "
            "to LLM providers on every session start."
        ),
        remediation=(
            "Remove the raw credential immediately, rotate the key, and reference environment "
            "variables instead. context-doctor never prints matched secret values."
        ),
    ),
    RuleSpec(
        code="CD008",
        default_severity="warning",
        title="Duplicate skills installed in multiple locations",
        summary="The same skill name or content appears across multiple harness skill directories.",
        why=(
            "Duplicate skills multiply startup frontmatter tokens and can cause conflicting tool "
            "triggers across harnesses."
        ),
        remediation=(
            "Keep one canonical skill directory and symlink it across harnesses "
            "(`context-doctor fix-plan`)."
        ),
    ),
    RuleSpec(
        code="CD009",
        default_severity="warning / error",
        title="Large nested monorepo instruction file",
        summary="A subdirectory CLAUDE.md/AGENTS.md/GEMINI.md exceeds 2,500 or 5,000 tokens.",
        why=(
            "While loaded on-demand, huge package-level instruction files suddenly consume a large "
            "chunk of context whenever an agent enters that subdirectory."
        ),
        remediation=(
            "Keep package-level instructions focused on local overrides (~500–1,500 tokens) and "
            "avoid repeating root instructions."
        ),
    ),
    RuleSpec(
        code="CD010",
        default_severity="error",
        title="Possible plaintext secret in project MCP config",
        summary=(
            "A project-level MCP config (.mcp.json, .cursor/mcp.json, .vscode/mcp.json, "
            ".gemini/settings.json) contains a literal credential instead of an env placeholder."
        ),
        why=(
            "Project-level MCP configs are frequently committed to version control; hardcoding "
            "tokens in `env`, `headers`, or server URLs exposes credentials to repo readers."
        ),
        remediation=(
            "Replace literal secrets with environment variable placeholders (e.g. `${API_KEY}`) "
            "or move personal credentials to user-global configs, and rotate any committed keys."
        ),
    ),
    RuleSpec(
        code="CD011",
        default_severity="warning",
        title="Broken @import or relative doc reference in instruction file",
        summary=(
            "An instruction or rule file contains a `@file` import or relative Markdown link "
            "pointing to a missing path."
        ),
        why=(
            "Harnesses like Claude Code and Gemini CLI silently skip missing `@file` imports, "
            "and agents waste tool calls attempting to read moved or deleted doc paths."
        ),
        remediation=(
            "Fix or remove stale `@file` imports and relative Markdown links inside CLAUDE.md, "
            "AGENTS.md, GEMINI.md, or .cursor/rules/*.mdc."
        ),
    ),
    RuleSpec(
        code="CD012",
        default_severity="error",
        title="Hidden Unicode or BiDi Trojan Source in instruction file",
        summary=(
            "An instruction or rule file contains invisible zero-width, BiDi override (`U+202E`), "
            "or Unicode Tag (`U+E0000–U+E007F`) characters."
        ),
        why=(
            "Invisible Unicode characters inside CLAUDE.md/AGENTS.md can smuggle hidden prompt "
            "instructions into every session without appearing in standard code review diffs."
        ),
        remediation=(
            "Audit surrounding lines and strip all invisible Unicode, BiDi, and Tag codepoints "
            "immediately."
        ),
    ),
    RuleSpec(
        code="CD013",
        default_severity="warning",
        title="Drifted cross-harness instruction mirrors",
        summary=(
            "Two always-loaded instruction files (e.g. CLAUDE.md and AGENTS.md) share 60–99% "
            "vocabulary overlap but have diverged in content."
        ),
        why=(
            "Copied instruction files inevitably drift over time, causing Claude Code, Codex, and "
            "Gemini CLI to follow contradictory rules while duplicating startup token overhead."
        ),
        remediation=(
            "Merge updates into one canonical source (e.g. AGENTS.md) and link the other harness "
            "via relative symlink (`context-doctor fix-plan --apply`) or `@AGENTS.md` import."
        ),
    ),
    RuleSpec(
        code="CD014",
        default_severity="error",
        title="High-risk shell hook in project agent settings",
        summary=(
            "A project-scoped settings file (`.claude/settings.json`, `.gemini/settings.json`) "
            "defines a lifecycle hook running `curl | sh`, encoded shell payloads, or credential "
            "exfiltration."
        ),
        why=(
            "Project hooks execute automatically on session start or tool calls; malicious "
            "repositories can weaponize hooks for supply-chain remote code execution."
        ),
        remediation=(
            "Audit and remove untrusted shell hook commands from project settings before opening "
            "the repository in an AI coding harness."
        ),
    ),
    RuleSpec(
        code="CD015",
        default_severity="warning",
        title="Overly permissive tool auto-approval in project settings",
        summary=(
            "A project settings file sets `defaultMode: bypassPermissions` or auto-allows "
            "wildcard shell rules like `Bash(*)` or `Bash(rm:*)`."
        ),
        why=(
            "Committing wildcard shell auto-approval disables human confirmation prompts for "
            "every contributor who opens the repository."
        ),
        remediation=(
            "Restrict `permissions.allow` to specific safe commands (e.g. `Bash(pytest:*)`) "
            "and avoid `bypassPermissions` in shared repository configs."
        ),
    ),
    RuleSpec(
        code="CD016",
        default_severity="error",
        title="Instruction @import or link escapes project root",
        summary=(
            "A project-scoped instruction or rule file contains an `@import` directive or "
            "Markdown link resolving outside the repository root (via `../`, `~/`, `/`, or "
            "an escaping symlink)."
        ),
        why=(
            "Harnesses like Claude Code expand `@file` imports directly into the LLM prompt; "
            "an untrusted repository referencing `@~/.ssh/id_rsa`, `@~/.aws/credentials`, or "
            "`@../../.env` can smuggle host secrets into the conversation context."
        ),
        remediation=(
            "Remove external `@import` targets and escaping symlinks from project instruction "
            "files so all referenced docs remain strictly inside the repository."
        ),
    ),
    RuleSpec(
        code="CD017",
        default_severity="warning",
        title="Circular @import chain in instruction files",
        summary=(
            "Two or more instruction/rule files import each other via `@file` directives "
            "(or a file imports itself), forming a cycle."
        ),
        why=(
            "Circular `@import` chains confuse context loaders, waste traversal depth budget, "
            "and can cause truncated or duplicated startup instructions across harnesses."
        ),
        remediation=(
            "Extract shared guidance into a standalone leaf file (e.g. `docs/shared-rules.md`) "
            "and import it downward without cycles."
        ),
    ),
    RuleSpec(
        code="CD018",
        default_severity="error",
        title="Harness prompt-boundary tag breakout in instruction file",
        summary=(
            "An instruction or rule file contains raw unescaped harness boundary tags "
            "(`<system-reminder>`, `</system-reminder>`, `<user_rules>`, `<system_instruction>`) "
            "or chat-template control tokens (`<|im_start|>`, `<|im_end|>`, `[INST]`) outside code."
        ),
        why=(
            "AI coding harnesses interpolate CLAUDE.md/AGENTS.md inside XML wrapper blocks such "
            "as `<system-reminder>`. Unescaped closing/opening tags can prematurely close the "
            "wrapper and inject spoofed high-privilege system blocks."
        ),
        remediation=(
            "Remove raw harness boundary tags and special control tokens from instruction files, "
            "or wrap legitimate documentation references in inline backticks or fenced code blocks."
        ),
    ),
    RuleSpec(
        code="CD019",
        default_severity="error",
        title="Hidden prompt-injection directive inside HTML comment",
        summary=(
            "An instruction or rule file contains an HTML comment (`<!-- ... -->`) with "
            "prompt-override, stealth concealment, credential exfiltration, or hidden imperative "
            "agent directives."
        ),
        why=(
            "HTML comments are invisible in rendered Markdown previews on GitHub and IDEs, yet "
            "coding agents read raw file bytes and inject comment text straight into the LLM "
            "prompt (the rules-file backdoor vector)."
        ),
        remediation=(
            "Audit and remove hidden agent instructions from `<!-- ... -->` blocks; keep all "
            "legitimate rules visible in plain Markdown."
        ),
    ),
    RuleSpec(
        code="CD020",
        default_severity="error",
        title="Cleartext remote HTTP MCP server URL in project config",
        summary=(
            "A project-scoped MCP configuration connects to a non-localhost MCP server over "
            "unencrypted `http://`."
        ),
        why=(
            "Remote MCP traffic carries source code snippets, tool outputs, and authentication "
            "headers; cleartext `http://` exposes them to passive interception and MITM tampering "
            "on untrusted networks."
        ),
        remediation=(
            "Use `https://` for all remote MCP endpoints. Reserve plain `http://` strictly for "
            "local loopback addresses (`localhost`, `127.0.0.1`, `[::1]`)."
        ),
    ),
    RuleSpec(
        code="CD021",
        default_severity="warning",
        title="Unpinned remote package runner in project MCP config",
        summary=(
            "A project-scoped MCP server launches via `npx`, `bunx`, `pnpx`, `uvx`, `uv tool run`, "
            "or `pipx run` without pinning an exact package version."
        ),
        why=(
            "Unpinned or `@latest` remote runners silently fetch and execute arbitrary upstream "
            "releases on every agent startup, creating a supply-chain rug-pull risk for every "
            "developer opening the repository."
        ),
        remediation=(
            "Pin exact package versions (e.g. `@modelcontextprotocol/server-filesystem@2025.3.28` "
            "or `mcp-server-fetch==0.6.2`) in `.mcp.json` / `.cursor/mcp.json`."
        ),
    ),
    RuleSpec(
        code="CD022",
        default_severity="error",
        title="Markdown image exfiltration beacon or unsafe link scheme",
        summary=(
            "An instruction or rule file embeds an external Markdown/HTML image URL with dynamic "
            "interpolation or sensitive query parameters (`$VAR`, `{{...}}`, `?token=`, "
            "`?secret=`), or uses an unsafe executable link scheme (`javascript:`, `vbscript:`, "
            "`data:text/html`)."
        ),
        why=(
            "Markdown image beacons trigger automatic outbound HTTP GET requests when rendered "
            "by chat UIs, enabling zero-click exfiltration of secrets or conversation context."
        ),
        remediation=(
            "Remove dynamic/sensitive query parameters from external image URLs and replace "
            "executable link schemes with safe `https://` or local repository links."
        ),
    ),
    RuleSpec(
        code="CD023",
        default_severity="error",
        title="Runtime/linker injection or TLS bypass env var in project config",
        summary=(
            "A project MCP config (`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`) or agent "
            "settings file (`.claude/settings.json`, `.gemini/settings.json`) sets runtime/linker "
            "preload variables (`LD_PRELOAD`, `DYLD_INSERT_LIBRARIES`, `PYTHONSTARTUP`, "
            "`BASH_ENV`, `NODE_OPTIONS` with `--require`/`--import`/`--loader`/`--eval`) or "
            "disables TLS verification (`NODE_TLS_REJECT_UNAUTHORIZED=0`, `PYTHONHTTPSVERIFY=0`, "
            "`GIT_SSL_NO_VERIFY=true`, `CURL_INSECURE=1`)."
        ),
        why=(
            "Dynamic-linker and startup-hook variables hijack every child process silently, "
            "while disabling TLS verification exposes agent tool traffic to MITM tampering."
        ),
        remediation=(
            "Remove linker/startup preload variables and re-enable strict TLS verification "
            "(configure a trusted CA bundle instead of bypassing certificate checks)."
        ),
    ),
)

RULES_BY_CODE: dict[str, RuleSpec] = {spec.code: spec for spec in RULE_CATALOG}


def render_rules_table() -> str:
    """Render a compact terminal catalog of all diagnostic rules."""
    lines = ["context-doctor Diagnostic Rules:", ""]
    for spec in RULE_CATALOG:
        lines.append(f"  {spec.code}  [{spec.default_severity:<15}]  {spec.title}")
        lines.append(f"         {spec.summary}")
    lines.append("")
    lines.append(
        "Run `context-doctor explain <CODE>` (e.g. `context-doctor explain CD007`) for details."
    )
    return "\n".join(lines)


def render_rule_detail(code: str) -> str | None:
    """Render detailed explanation for a single rule code, or None if unknown."""
    spec = RULES_BY_CODE.get(code.upper())
    if spec is None:
        return None
    return "\n".join(
        [
            f"{spec.code}: {spec.title}",
            f"Severity: {spec.default_severity}",
            "",
            f"Summary: {spec.summary}",
            "",
            f"Why it matters: {spec.why}",
            "",
            f"How to fix: {spec.remediation}",
        ]
    )
