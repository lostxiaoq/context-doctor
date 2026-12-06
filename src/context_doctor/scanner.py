"""Read-only, secret-safe discovery of AI coding agent context files, skills, and MCP configs."""

from __future__ import annotations

import hashlib
import json
import os
import re
from fnmatch import fnmatch
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from context_doctor.config import load_project_config
from context_doctor.mcp_probe import measure_tools_payload, probe_http_mcp, probe_stdio_mcp
from context_doctor.models import ContextItem, ContextReport, McpServerInfo, SkillSummary
from context_doctor.tokenizer import count_tokens, tokenizer_backend

# Conservative per-tool schema overhead in tokens (JSON schema + descriptions + parameter docs).
AVG_TOKENS_PER_MCP_TOOL = 220

# Known popular MCP servers: (keyword_substr, typical_tool_count)
# Used ONLY when live schema isn't supplied; always marked as token_source="catalog".
KNOWN_MCP_CATALOG: tuple[tuple[str, int], ...] = (
    ("github", 28),
    ("playwright", 22),
    ("chrome-devtools", 26),
    ("chrome_devtools", 26),
    ("cua_driver", 45),
    ("telegram", 32),
    ("slack", 18),
    ("notion", 19),
    ("linear", 20),
    ("jira", 24),
    ("sentry", 16),
    ("supabase", 24),
    ("postgres", 8),
    ("sqlite", 7),
    ("filesystem", 14),
    ("blender", 18),
    ("figma", 12),
    ("context7", 2),
    ("fetch", 2),
    ("memory", 9),
    ("sequential-thinking", 1),
    ("puppeteer", 8),
    ("brave-search", 2),
    ("exa", 5),
    ("tavily", 4),
    ("obsidian", 14),
)

DEFAULT_MCP_ESTIMATED_TOOLS = 8

# Relative paths within a project root: (relative_path, harness, category, always_loaded)
PROJECT_SINGLE_FILES: tuple[tuple[str, str, str, bool], ...] = (
    ("CLAUDE.md", "claude", "instructions", True),
    ("CLAUDE.local.md", "claude", "instructions", True),
    (".claude/CLAUDE.md", "claude", "instructions", True),
    ("AGENTS.md", "codex", "instructions", True),
    ("GEMINI.md", "gemini", "instructions", True),
    (".cursorrules", "cursor", "rules", True),
    (".windsurfrules", "windsurf", "rules", True),
    (".clinerules", "cline", "rules", True),
    (".github/copilot-instructions.md", "copilot", "instructions", True),
)

# Relative glob patterns within a project root: (glob, harness, category, always_loaded)
PROJECT_GLOB_FILES: tuple[tuple[str, str, str, bool], ...] = (
    (".claude/rules/*.md", "claude", "rules", True),
    (".claude/commands/*.md", "claude", "commands", False),
    (".cursor/rules/*.mdc", "cursor", "rules", True),
    (".cursor/rules/*.md", "cursor", "rules", True),
    (".github/instructions/*.instructions.md", "copilot", "rules", True),
)

PROJECT_SKILL_GLOBS: tuple[tuple[str, str], ...] = (
    (".claude/skills/**/SKILL.md", "claude"),
    (".agents/skills/**/SKILL.md", "generic"),
    (".codex/skills/**/SKILL.md", "codex"),
    (".gemini/skills/**/SKILL.md", "gemini"),
)

PROJECT_MCP_FILES: tuple[tuple[str, str], ...] = (
    (".mcp.json", "claude"),
    (".cursor/mcp.json", "cursor"),
    (".vscode/mcp.json", "copilot"),
    (".gemini/settings.json", "gemini"),
)

# Subdirectory instruction files loaded on-demand by coding agents in monorepos
NESTED_INSTRUCTION_FILENAMES: dict[str, str] = {
    "CLAUDE.md": "claude",
    "CLAUDE.local.md": "claude",
    "AGENTS.md": "codex",
    "GEMINI.md": "gemini",
}

NESTED_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        "target",
        "__pycache__",
        ".next",
        ".nuxt",
        ".turbo",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".claude",
        ".cursor",
        ".codex",
        ".gemini",
        ".agents",
        "vendor",
        "coverage",
    }
)


def _scan_nested_instructions(
    root_path: Path,
    home_path: Path,
    seen_files: set[Path],
    *,
    max_depth: int = 4,
) -> list[ContextItem]:
    """Walk subdirectories (pruned & bounded) for nested CLAUDE.md / AGENTS.md / GEMINI.md."""
    found: list[ContextItem] = []
    root_str = str(root_path)

    for dirpath, dirnames, filenames in os.walk(root_path):
        rel = os.path.relpath(dirpath, root_str)
        depth = 0 if rel == "." else rel.count(os.sep) + 1

        # Prune ignored/hidden dependency trees and cap recursion depth
        if depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(
                d for d in dirnames if d not in NESTED_SKIP_DIRS and not d.startswith(".")
            )

        if depth == 0:
            continue

        for filename in sorted(filenames):
            harness = NESTED_INSTRUCTION_FILENAMES.get(filename)
            if not harness:
                continue
            candidate = Path(dirpath) / filename
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            item = _make_context_item(
                candidate,
                root_path,
                home_path,
                "project",
                harness,
                "nested-instructions",
                False,
            )
            if item:
                found.append(item)

    return found


def _display_path(path: Path, root: Path, home: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        pass
    try:
        rel_home = path.resolve().relative_to(home.resolve())
        return f"~/{rel_home}"
    except ValueError:
        return str(path)


def _read_text_safe(path: Path, max_bytes: int = 2_000_000) -> str | None:
    try:
        if not path.is_file():
            return None
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _count_code_block_lines(text: str) -> int:
    in_fence = False
    count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            count += 1
    return count


def _normalize_hash(text: str) -> str:
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _cursor_rule_always_loaded(text: str, path: Path) -> bool:
    """Cursor .mdc rules with ``alwaysApply: false`` or path-scoped ``globs:`` are lazy-loaded."""
    if path.suffix != ".mdc":
        return True
    fm, _ = _split_frontmatter(text)
    if not fm:
        return True
    always_apply = fm.get("alwaysApply")
    if isinstance(always_apply, str) and always_apply.lower() == "false":
        return False
    if isinstance(always_apply, str) and always_apply.lower() == "true":
        return True
    if fm.get("globs"):
        return False
    return True


def _split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Minimal, dependency-free YAML frontmatter parser for SKILL.md and .mdc files."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :])

    result: dict[str, str] = {}
    current_key: str | None = None
    block_lines: list[str] = []

    def _flush() -> None:
        nonlocal current_key, block_lines
        if current_key is not None and block_lines:
            result[current_key] = " ".join(part.strip() for part in block_lines if part.strip())
        current_key = None
        block_lines = []

    for raw in fm_lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if current_key is not None and (raw.startswith(" ") or raw.startswith("\t")):
            block_lines.append(raw.strip())
            continue
        _flush()
        match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", raw)
        if not match:
            continue
        key, val = match.group(1), match.group(2).strip()
        if val in ("|", ">", "|-", ">-"):
            current_key = key
            block_lines = []
        else:
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            result[key] = val

    _flush()
    return result, body


def _make_context_item(
    path: Path,
    root: Path,
    home: Path,
    scope: str,
    harness: str,
    category: str,
    always_loaded: bool,
) -> ContextItem | None:
    text = _read_text_safe(path)
    if text is None:
        return None
    if harness == "cursor" and category == "rules":
        always_loaded = _cursor_rule_always_loaded(text, path)

    return ContextItem(
        path=_display_path(path, root, home),
        scope=scope,
        harness=harness,
        category=category,
        always_loaded=always_loaded,
        bytes_size=len(text.encode("utf-8")),
        lines=len(text.splitlines()),
        tokens=count_tokens(text),
        content_hash=_normalize_hash(text),
        code_block_lines=_count_code_block_lines(text),
    )


def _scan_skill_file(
    path: Path,
    root: Path,
    home: Path,
    scope: str,
    harness: str,
) -> SkillSummary | None:
    text = _read_text_safe(path)
    if text is None:
        return None
    fm, body = _split_frontmatter(text)
    name = fm.get("name") or path.parent.name
    description = fm.get("description") or ""
    desc_tokens = count_tokens(description) if description else count_tokens(name)
    body_tokens = count_tokens(body)
    return SkillSummary(
        name=name,
        path=_display_path(path, root, home),
        scope=scope,
        harness=harness,
        description_tokens=desc_tokens,
        body_tokens=body_tokens,
        total_tokens=count_tokens(text),
        content_hash=_normalize_hash(text),
    )


def _sanitize_command_hint(cfg: dict[str, Any]) -> tuple[str, str]:
    """Extract transport + safe basename/hostname; never leak secrets or env."""
    url = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
    if isinstance(url, str) and url.strip():
        parsed = urlparse(url.strip())
        scheme = parsed.scheme.lower()
        if "sse" in url.lower():
            transport = "sse"
        elif scheme in ("http", "https"):
            transport = "http"
        else:
            transport = "unknown"
        host = parsed.hostname or "remote"
        return transport, host

    cmd = cfg.get("command")
    if isinstance(cmd, str) and cmd.strip():
        base = os.path.basename(cmd.strip())
        # Include first safe package-like arg for npx/uvx/python (strip flags & paths with secrets)
        args = cfg.get("args")
        if isinstance(args, list) and base in ("npx", "uvx", "bunx", "node", "python", "python3"):
            for arg in args:
                if not isinstance(arg, str):
                    continue
                if arg.startswith("-") or "=" in arg or "://" in arg:
                    continue
                pkg = os.path.basename(arg) if ("/" in arg and not arg.startswith("@")) else arg
                return "stdio", f"{base} {pkg}"
        return "stdio", base

    return "unknown", "unknown"


def _estimate_mcp_tokens(name: str, command_hint: str, disabled: bool) -> tuple[int, int, str]:
    if disabled:
        return 0, 0, "disabled"
    haystack = f"{name} {command_hint}".lower().replace("-", "_")
    for keyword, tool_count in KNOWN_MCP_CATALOG:
        if keyword.replace("-", "_") in haystack:
            return tool_count, tool_count * AVG_TOKENS_PER_MCP_TOOL, "catalog"
    return (
        DEFAULT_MCP_ESTIMATED_TOOLS,
        DEFAULT_MCP_ESTIMATED_TOOLS * AVG_TOKENS_PER_MCP_TOOL,
        "default-heuristic",
    )


def _parse_mcp_file(
    path: Path,
    root: Path,
    home: Path,
    scope: str,
    harness: str,
    project_key: str | None = None,
    *,
    probe_mcp: bool = False,
    probe_timeout: float = 8.0,
    schema_files: dict[str, Path] | None = None,
) -> list[McpServerInfo]:
    text = _read_text_safe(path)
    if text is None:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    server_maps: list[tuple[str, dict[str, Any]]] = []
    for key in ("mcpServers", "servers"):
        candidate = data.get(key)
        if isinstance(candidate, dict):
            server_maps.append((scope, candidate))

    # Claude Code ~/.claude.json stores project-specific MCPs under projects[abs_path].mcpServers
    if project_key and isinstance(data.get("projects"), dict):
        proj_cfg = data["projects"].get(project_key)
        if isinstance(proj_cfg, dict) and isinstance(proj_cfg.get("mcpServers"), dict):
            server_maps.append(("project", proj_cfg["mcpServers"]))

    servers: list[McpServerInfo] = []
    src = _display_path(path, root, home)
    for srv_scope, mapping in server_maps:
        for name, cfg in mapping.items():
            if not isinstance(cfg, dict):
                continue
            srv_name = str(name)
            disabled = bool(cfg.get("disabled", False)) or cfg.get("enabled") is False
            transport, hint = _sanitize_command_hint(cfg)
            est_tools, est_tokens, token_source = _estimate_mcp_tokens(srv_name, hint, disabled)
            top_tools: tuple[tuple[str, int], ...] = ()
            probe_error: str | None = None

            if not disabled and schema_files and srv_name in schema_files:
                schema_text = _read_text_safe(schema_files[srv_name])
                if schema_text is not None:
                    try:
                        parsed_schema = json.loads(schema_text)
                        tools_list = (
                            parsed_schema.get("tools")
                            if isinstance(parsed_schema, dict)
                            else parsed_schema
                        )
                        if isinstance(tools_list, list):
                            measured = measure_tools_payload(tools_list)
                            est_tools = measured.tool_count
                            est_tokens = measured.schema_tokens
                            token_source = "schema-file"
                            top_tools = measured.top_tools
                    except json.JSONDecodeError:
                        probe_error = "Invalid schema JSON"
            elif not disabled and probe_mcp and transport == "stdio":
                cmd = cfg.get("command")
                raw_args = cfg.get("args")
                raw_env = cfg.get("env")
                if isinstance(cmd, str) and cmd.strip():
                    arg_list = (
                        [str(a) for a in raw_args if isinstance(a, str)]
                        if isinstance(raw_args, list)
                        else []
                    )
                    env_map = (
                        {str(k): str(v) for k, v in raw_env.items()}
                        if isinstance(raw_env, dict)
                        else None
                    )
                    probed = probe_stdio_mcp(
                        cmd.strip(), arg_list, env_map, timeout=probe_timeout
                    )
                    if probed.ok:
                        est_tools = probed.tool_count
                        est_tokens = probed.schema_tokens
                        token_source = "live-probe"
                        top_tools = probed.top_tools
                    else:
                        probe_error = probed.error
            elif not disabled and probe_mcp and transport in ("http", "sse"):
                url_val = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
                raw_headers = cfg.get("headers")
                if isinstance(url_val, str) and url_val.strip():
                    header_map = (
                        {str(k): str(v) for k, v in raw_headers.items()}
                        if isinstance(raw_headers, dict)
                        else None
                    )
                    probed = probe_http_mcp(
                        url_val.strip(), header_map, timeout=probe_timeout
                    )
                    if probed.ok:
                        est_tools = probed.tool_count
                        est_tokens = probed.schema_tokens
                        token_source = "live-probe"
                        top_tools = probed.top_tools
                    else:
                        probe_error = probed.error

            servers.append(
                McpServerInfo(
                    name=srv_name,
                    source_path=src,
                    scope=srv_scope,
                    harness=harness,
                    transport=transport,
                    command_hint=hint,
                    disabled=disabled,
                    estimated_tools=est_tools,
                    estimated_tokens=est_tokens,
                    token_source=token_source,
                    top_tools=top_tools,
                    probe_error=probe_error,
                )
            )
    return servers


def scan_project(
    root: str | Path = ".",
    *,
    include_global: bool = False,
    window_tokens: int | None = None,
    home_dir: str | Path | None = None,
    run_analysis: bool = True,
    probe_mcp: bool = False,
    probe_timeout: float = 8.0,
    mcp_schema_files: dict[str, str | Path] | None = None,
    ignore_rules: set[str] | frozenset[str] | None = None,
    ignore_paths: tuple[str, ...] | list[str] | None = None,
    scan_nested: bool | None = None,
    nested_max_depth: int = 4,
) -> ContextReport:
    """Scan a workspace (and optionally global user agent configs) for startup context overhead."""
    root_path = Path(root).expanduser().resolve()
    home_path = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()
    cfg = load_project_config(root_path)
    effective_window = (
        window_tokens
        if window_tokens is not None
        else (cfg.window_tokens if cfg.window_tokens is not None else 200_000)
    )
    effective_ignore_rules = frozenset(cfg.ignore_rules) | frozenset(
        r.upper() for r in (ignore_rules or ())
    )
    effective_ignore_paths = tuple(cfg.ignore_paths) + tuple(ignore_paths or ())
    effective_scan_nested = (
        scan_nested
        if scan_nested is not None
        else (cfg.scan_nested if cfg.scan_nested is not None else True)
    )

    def _is_ignored(display_path: str) -> bool:
        return any(fnmatch(display_path, pat) for pat in effective_ignore_paths)

    resolved_schemas = (
        {k: Path(v).expanduser().resolve() for k, v in mcp_schema_files.items()}
        if mcp_schema_files
        else None
    )

    report = ContextReport(
        root=str(root_path),
        include_global=include_global,
        window_tokens=effective_window,
        tokenizer=tokenizer_backend(),
    )

    seen_files: set[Path] = set()
    seen_skills: set[Path] = set()

    # 1. Project single files
    for rel, harness, category, always_loaded in PROJECT_SINGLE_FILES:
        candidate = root_path / rel
        if candidate.is_file():
            resolved = candidate.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            item = _make_context_item(
                candidate, root_path, home_path, "project", harness, category, always_loaded
            )
            if item:
                report.items.append(item)

    # 2. Project globbed rule/command files
    for pattern, harness, category, always_loaded in PROJECT_GLOB_FILES:
        for candidate in sorted(root_path.glob(pattern)):
            if not candidate.is_file():
                continue
            resolved = candidate.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            item = _make_context_item(
                candidate, root_path, home_path, "project", harness, category, always_loaded
            )
            if item:
                report.items.append(item)

    # 2b. Nested monorepo instructions (loaded lazily when agent enters subdirectory)
    if effective_scan_nested:
        report.items.extend(
            _scan_nested_instructions(
                root_path,
                home_path,
                seen_files,
                max_depth=nested_max_depth,
            )
        )

    # 3. Project skills
    for pattern, harness in PROJECT_SKILL_GLOBS:
        for candidate in sorted(root_path.glob(pattern)):
            if not candidate.is_file():
                continue
            resolved = candidate.resolve()
            if resolved in seen_skills:
                continue
            seen_skills.add(resolved)
            skill = _scan_skill_file(candidate, root_path, home_path, "project", harness)
            if skill:
                report.skills.append(skill)

    # 4. Project MCP files
    for rel, harness in PROJECT_MCP_FILES:
        candidate = root_path / rel
        if candidate.is_file():
            report.mcp_servers.extend(
                _parse_mcp_file(
                    candidate,
                    root_path,
                    home_path,
                    "project",
                    harness,
                    probe_mcp=probe_mcp,
                    probe_timeout=probe_timeout,
                    schema_files=resolved_schemas,
                )
            )

    # 5. Optional user-global configs
    if include_global:
        global_files: tuple[tuple[Path, str, str, bool], ...] = (
            (home_path / ".claude" / "CLAUDE.md", "claude", "instructions", True),
            (home_path / ".codex" / "AGENTS.md", "codex", "instructions", True),
            (home_path / ".gemini" / "GEMINI.md", "gemini", "instructions", True),
        )
        for candidate, harness, category, always_loaded in global_files:
            if candidate.is_file():
                resolved = candidate.resolve()
                if resolved not in seen_files:
                    seen_files.add(resolved)
                    item = _make_context_item(
                        candidate, root_path, home_path, "global", harness, category, always_loaded
                    )
                    if item:
                        report.items.append(item)

        global_skill_roots: tuple[tuple[Path, str], ...] = (
            (home_path / ".claude" / "skills", "claude"),
            (home_path / ".agents" / "skills", "generic"),
            (home_path / ".gemini" / "config" / "skills", "gemini"),
            (home_path / ".codex" / "skills", "codex"),
        )
        for base_dir, harness in global_skill_roots:
            if not base_dir.is_dir():
                continue
            for candidate in sorted(base_dir.glob("**/SKILL.md")):
                if not candidate.is_file():
                    continue
                resolved = candidate.resolve()
                if resolved in seen_skills:
                    continue
                seen_skills.add(resolved)
                skill = _scan_skill_file(candidate, root_path, home_path, "global", harness)
                if skill:
                    report.skills.append(skill)

        global_mcp_files: tuple[tuple[Path, str, str | None], ...] = (
            (home_path / ".claude.json", "claude", str(root_path)),
            (home_path / ".cursor" / "mcp.json", "cursor", None),
            (home_path / ".gemini" / "settings.json", "gemini", None),
            (home_path / ".gemini" / "antigravity" / "mcp_config.json", "antigravity", None),
        )
        for candidate, harness, proj_key in global_mcp_files:
            if candidate.is_file():
                report.mcp_servers.extend(
                    _parse_mcp_file(
                        candidate,
                        root_path,
                        home_path,
                        "global",
                        harness,
                        proj_key,
                        probe_mcp=probe_mcp,
                        probe_timeout=probe_timeout,
                        schema_files=resolved_schemas,
                    )
                )

    # Apply configured ignore_paths filter
    if effective_ignore_paths:
        report.items = [i for i in report.items if not _is_ignored(i.path)]
        report.skills = [s for s in report.skills if not _is_ignored(s.path)]

    # Sort items/skills/mcp deterministically by descending token cost
    report.items.sort(key=lambda i: (-i.tokens, i.path))
    report.skills.sort(key=lambda s: (-s.description_tokens, s.name))
    report.mcp_servers.sort(key=lambda m: (-m.estimated_tokens, m.name))

    if run_analysis:
        from context_doctor.analyzer import analyze_report

        analyze_report(
            report,
            root_path=root_path,
            home_path=home_path,
            ignore_rules=effective_ignore_rules,
        )

    return report
