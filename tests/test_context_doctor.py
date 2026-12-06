"""Comprehensive tests for context-doctor."""

from __future__ import annotations

import json
from pathlib import Path

from context_doctor import Severity, count_tokens, scan_project
from context_doctor.cli import main
from context_doctor.report import render_json, render_markdown, render_terminal


def test_tokenizer_handles_empty_ascii_code_and_cjk() -> None:
    assert count_tokens("") == 0
    assert count_tokens("hello world") >= 2
    assert count_tokens("def calculate_startup_budget(items): return sum(items)") > 5
    assert count_tokens("你好世界，这是一个上下文审计工具。") >= 10


def test_scanner_project_files_and_cursor_mdc_lazy_rules(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("# Project Guide\nKeep PRs small.\n", encoding="utf-8")
    rules_dir = tmp_path / ".cursor" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "always.mdc").write_text(
        "---\ndescription: Global style\nalwaysApply: true\n---\nAlways format code.\n",
        encoding="utf-8",
    )
    (rules_dir / "scoped.mdc").write_text(
        "---\ndescription: SQL only\nglobs: '**/*.sql'\n---\nUse lowercase SQL keywords.\n",
        encoding="utf-8",
    )
    (rules_dir / "manual.mdc").write_text(
        "---\ndescription: Manual rule\nalwaysApply: false\n---\nOnly when requested.\n",
        encoding="utf-8",
    )

    report = scan_project(tmp_path, include_global=False)
    by_path = {i.path: i for i in report.items}

    assert by_path["CLAUDE.md"].always_loaded is True
    assert by_path[".cursor/rules/always.mdc"].always_loaded is True
    assert by_path[".cursor/rules/scoped.mdc"].always_loaded is False
    assert by_path[".cursor/rules/manual.mdc"].always_loaded is False
    assert report.instruction_tokens == (
        by_path["CLAUDE.md"].tokens + by_path[".cursor/rules/always.mdc"].tokens
    )
    assert report.lazy_item_tokens == (
        by_path[".cursor/rules/scoped.mdc"].tokens + by_path[".cursor/rules/manual.mdc"].tokens
    )


def test_scanner_skills_splits_frontmatter_and_lazy_body(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".claude" / "skills" / "deploy-helper"
    skill_dir.mkdir(parents=True)
    body = "\n".join(f"Step {i}: run verification command and inspect logs." for i in range(120))
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: deploy-helper\n"
        "description: >\n"
        "  Deploy staging builds safely and check rollout health.\n"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )

    report = scan_project(tmp_path, include_global=False)
    assert len(report.skills) == 1
    skill = report.skills[0]
    assert skill.name == "deploy-helper"
    assert skill.description_tokens < 30
    assert skill.body_tokens > 500
    assert report.skill_startup_tokens == skill.description_tokens + 12
    assert report.skill_lazy_tokens == skill.body_tokens


def test_mcp_scanner_never_leaks_secrets_or_query_params(tmp_path: Path) -> None:
    secret_env = "SUPER_SECRET_TOKEN_XYZ_999999"
    secret_header = "Bearer SECRET_HEADER_VALUE_888888"
    secret_query = "api_key=SECRET_QUERY_777777"

    mcp_config = {
        "mcpServers": {
            "github": {
                "command": "/usr/local/bin/npx",
                "args": ["-y", "@modelcontextprotocol/server-github", "--token=INLINE_SECRET_111"],
                "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": secret_env},
            },
            "remote-api": {
                "url": f"https://mcp.example.com/sse?{secret_query}",
                "headers": {"Authorization": secret_header},
            },
            "paused-server": {
                "command": "uvx",
                "args": ["mcp-server-postgres"],
                "disabled": True,
            },
        }
    }
    (tmp_path / ".mcp.json").write_text(json.dumps(mcp_config), encoding="utf-8")

    report = scan_project(tmp_path, include_global=False)
    assert len(report.mcp_servers) == 3

    by_name = {m.name: m for m in report.mcp_servers}
    assert by_name["github"].transport == "stdio"
    assert by_name["github"].command_hint == "npx @modelcontextprotocol/server-github"
    assert by_name["github"].token_source == "catalog"
    assert by_name["remote-api"].transport == "sse"
    assert by_name["remote-api"].command_hint == "mcp.example.com"
    assert by_name["paused-server"].disabled is True
    assert by_name["paused-server"].estimated_tokens == 0

    # Verify zero secret leakage across all renderers
    serialized = "\n".join(
        [render_json(report), render_terminal(report), render_markdown(report)]
    )
    for forbidden in (secret_env, secret_header, secret_query, "INLINE_SECRET_111"):
        assert forbidden not in serialized


def test_diagnostics_rules_cd001_through_cd007(tmp_path: Path) -> None:
    # Duplicate content across CLAUDE.md and AGENTS.md -> CD004
    dup_body = "Always run unit tests before opening a pull request.\n" * 40
    (tmp_path / "CLAUDE.md").write_text(dup_body, encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text(dup_body, encoding="utf-8")

    # Oversized file with large code block + fake secret -> CD001, CD006, CD007
    fake_secret = "sk-proj-" + "A" * 32
    code_lines = "\n".join(f"print('line {i}')" for i in range(90))
    bloated_text = (
        "# Huge Rules\n"
        + ("Detailed architectural prose about microservices and queues.\n" * 450)
        + f"```python\n{code_lines}\n```\n"
        + f"TEMP_KEY = {fake_secret}\n"
    )
    (tmp_path / "GEMINI.md").write_text(bloated_text, encoding="utf-8")

    # Bloated skill description -> CD005
    skill_dir = tmp_path / ".claude" / "skills" / "verbose-skill"
    skill_dir.mkdir(parents=True)
    long_desc = " ".join(f"triggerword{i}" for i in range(160))
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: verbose-skill\ndescription: {long_desc}\n---\nShort body.\n",
        encoding="utf-8",
    )

    # 6 active MCP servers -> CD003 + CD002
    servers = {
        f"srv-{i}": {"command": "npx", "args": ["-y", name]}
        for i, name in enumerate(["github", "playwright", "slack", "notion", "sentry", "linear"])
    }
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")

    report = scan_project(tmp_path, include_global=False)
    codes = {d.code for d in report.diagnostics}
    assert {"CD001", "CD002", "CD003", "CD004", "CD005", "CD006", "CD007"}.issubset(codes)

    # CD007 must NEVER echo the secret value
    all_output = render_json(report) + render_terminal(report) + render_markdown(report)
    assert fake_secret not in all_output
    cd007 = next(d for d in report.diagnostics if d.code == "CD007")
    assert cd007.severity is Severity.ERROR
    assert "line" in cd007.message


def test_global_scope_isolated_home(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    proj.mkdir()
    fake_home = tmp_path / "home"
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".claude" / "CLAUDE.md").write_text(
        "Global preference: be concise.\n", encoding="utf-8"
    )
    (fake_home / ".claude.json").write_text(
        json.dumps(
            {
                "mcpServers": {"fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}},
                "projects": {
                    str(proj.resolve()): {
                        "mcpServers": {"postgres": {"command": "npx", "args": ["-y", "postgres"]}}
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    proj_only = scan_project(proj, include_global=False, home_dir=fake_home)
    assert proj_only.total_startup_tokens == 0

    with_global = scan_project(proj, include_global=True, home_dir=fake_home)
    assert any(i.scope == "global" and i.path == "~/.claude/CLAUDE.md" for i in with_global.items)
    names = {m.name for m in with_global.mcp_servers}
    assert {"fetch", "postgres"} == names


def test_cli_scan_check_and_init_ci(tmp_path: Path, capsys) -> None:
    (tmp_path / "CLAUDE.md").write_text("Keep commits atomic.\n" * 50, encoding="utf-8")

    # Implicit scan with JSON output
    rc = main([str(tmp_path), "--format", "json"])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["summary"]["instruction_tokens"] > 0

    # Check within budget -> exit 0
    rc_ok = main(["check", str(tmp_path), "--max-tokens", "5000", "--format", "markdown"])
    assert rc_ok == 0
    md_out = capsys.readouterr().out
    assert "## context-doctor Report" in md_out

    # Check over budget -> exit 1
    rc_fail = main(["check", str(tmp_path), "--max-tokens", "10"])
    assert rc_fail == 1
    err_text = capsys.readouterr().err
    assert "exceeds --max-tokens" in err_text

    # init-ci outputs GitHub Actions snippet
    rc_ci = main(["init-ci"])
    assert rc_ci == 0
    ci_out = capsys.readouterr().out
    assert "uvx context-doctor check" in ci_out
