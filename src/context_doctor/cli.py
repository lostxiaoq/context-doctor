"""Command-line interface for context-doctor."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from context_doctor import __version__
from context_doctor.badge import render_badge_json, render_badge_svg
from context_doctor.config import load_project_config
from context_doctor.diff import diff_report_files, render_diff_markdown, render_diff_terminal
from context_doctor.fix_plan import (
    apply_fix_plan,
    build_fix_plan,
    render_apply_outcomes,
    render_fix_plan,
)
from context_doctor.html_report import render_html
from context_doctor.models import Severity
from context_doctor.profiler import (
    profile_target,
    render_profile_json,
    render_profile_markdown,
    render_profile_terminal,
)
from context_doctor.report import render_json, render_markdown, render_terminal
from context_doctor.rules import render_rule_detail, render_rules_table
from context_doctor.sarif import render_sarif
from context_doctor.scanner import scan_project
from context_doctor.workspace import (
    render_workspace_json,
    render_workspace_markdown,
    render_workspace_terminal,
    scan_workspace,
)

# Preset (context_window_tokens, input_price_usd_per_1m) for popular frontier coding models.
MODEL_PRESETS: dict[str, tuple[int, float]] = {
    "claude-sonnet": (200_000, 3.0),
    "claude-opus": (200_000, 15.0),
    "claude-haiku": (200_000, 0.8),
    "gpt-5": (400_000, 1.25),
    "gemini-pro": (1_000_000, 1.25),
}

_CI_WORKFLOW_SNIPPET = f"""name: Context Budget Check

on:
  pull_request:
    paths:
      - "CLAUDE.md"
      - "AGENTS.md"
      - "GEMINI.md"
      - ".cursorrules"
      - ".cursor/**"
      - ".claude/**"
      - ".mcp.json"

jobs:
  context-doctor:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: lostxiaoq/context-doctor@v{__version__}
        with:
          max-tokens: 8000
          fail-on-error: true
"""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="context-doctor",
        description=(
            "Audit startup token overhead, bloat, duplicates, and MCP tax across "
            "AI coding agent configs (CLAUDE.md, AGENTS.md, Cursor, Skills, MCP)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")

    def _add_scan_args(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "path",
            nargs="?",
            default=".",
            help="Project directory to audit (default: current directory).",
        )
        p.add_argument(
            "--global",
            dest="include_global",
            action="store_true",
            help="Also include user-global configs (~/.claude, ~/.codex, ~/.cursor, ~/.gemini).",
        )
        p.add_argument(
            "--model",
            choices=tuple(MODEL_PRESETS.keys()),
            default=None,
            help=(
                "Preset model window & pricing (sets --window and --price-per-m defaults: "
                + ", ".join(MODEL_PRESETS.keys())
                + ")."
            ),
        )
        p.add_argument(
            "--window",
            type=int,
            default=None,
            help="Model context window size in tokens (default: --model, config, or 200000).",
        )
        p.add_argument(
            "--format",
            choices=("terminal", "json", "markdown", "sarif", "html"),
            default="terminal",
            help="Output format (default: terminal).",
        )
        p.add_argument(
            "--output",
            default=None,
            metavar="FILE",
            help="Optional file path to write the rendered report instead of stdout.",
        )
        p.add_argument(
            "--top",
            type=int,
            default=10,
            help="Maximum number of entries to display per section (default: 10).",
        )
        p.add_argument(
            "--price-per-m",
            type=float,
            default=None,
            help="Input token price per 1M tokens in USD for cost estimate (default: 3.0).",
        )
        p.add_argument(
            "--probe-mcp",
            action="store_true",
            help=(
                "Opt-in: probe local stdio and remote Streamable HTTP/SSE MCP servers via "
                "tools/list to count exact tool-schema tokens."
            ),
        )
        p.add_argument(
            "--probe-timeout",
            type=float,
            default=8.0,
            help="Per-server timeout in seconds when --probe-mcp is enabled (default: 8.0).",
        )
        p.add_argument(
            "--mcp-schema",
            action="append",
            default=[],
            metavar="NAME=PATH",
            help="Measure exact tokens for MCP server NAME from a saved tools/list JSON file.",
        )
        p.add_argument(
            "--ignore-rule",
            action="append",
            default=[],
            metavar="CODE",
            help="Suppress a diagnostic rule code (e.g., --ignore-rule CD006). Repeatable.",
        )
        p.add_argument(
            "--no-nested",
            action="store_true",
            help="Skip scanning subdirectories for nested CLAUDE.md/AGENTS.md/GEMINI.md files.",
        )

    scan_p = sub.add_parser("scan", help="Inspect startup context overhead and print diagnostics.")
    _add_scan_args(scan_p)

    check_p = sub.add_parser(
        "check",
        help="CI budget gate: exit non-zero if startup tokens exceed --max-tokens or errors exist.",
    )
    _add_scan_args(check_p)
    check_p.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Maximum allowed startup tokens before exiting 1 (default: config or 12000).",
    )
    check_p.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Also exit 1 if any ERROR-severity diagnostic (e.g., CD007 secret leak) is present.",
    )
    check_p.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Also exit 1 if any WARNING or ERROR diagnostic is present.",
    )

    diff_p = sub.add_parser(
        "diff",
        help="Compare two saved `context-doctor scan --format json` reports.",
    )
    diff_p.add_argument("before", help="Path to baseline JSON report.")
    diff_p.add_argument("after", help="Path to new JSON report.")
    diff_p.add_argument(
        "--format",
        choices=("terminal", "json", "markdown"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    diff_p.add_argument(
        "--output",
        default=None,
        metavar="FILE",
        help="Optional file path to write the rendered diff instead of stdout.",
    )
    diff_p.add_argument(
        "--max-token-delta",
        type=int,
        default=None,
        metavar="TOKENS",
        help="Maximum allowed startup token increase (e.g. 500) before flagging a regression.",
    )
    diff_p.add_argument(
        "--fail-on-regression",
        action="store_true",
        help=(
            "Exit 1 if new ERROR/WARNING diagnostics are introduced or --max-token-delta "
            "is exceeded."
        ),
    )

    fix_p = sub.add_parser(
        "fix-plan",
        help="Print (or safely --apply) symlink deduplication for identical instructions/skills.",
    )
    fix_p.add_argument("path", nargs="?", default=".", help="Project directory to inspect.")
    fix_p.add_argument(
        "--global",
        dest="include_global",
        action="store_true",
        help="Also inspect user-global configs (~/.claude, ~/.codex, ~/.cursor, ~/.gemini).",
    )
    fix_p.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Opt-in: atomically replace verified-identical duplicate instruction files with "
            "relative symlinks (never deletes skill directories)."
        ),
    )

    badge_p = sub.add_parser(
        "badge",
        help="Generate a shields.io JSON endpoint or standalone SVG context-health badge.",
    )
    badge_p.add_argument("path", nargs="?", default=".", help="Project directory to audit.")
    badge_p.add_argument(
        "--global",
        dest="include_global",
        action="store_true",
        help="Also include user-global configs (~/.claude, ~/.codex, ~/.cursor, ~/.gemini).",
    )
    badge_p.add_argument(
        "--window",
        type=int,
        default=None,
        help="Model context window size in tokens (default: config or 200000).",
    )
    badge_p.add_argument(
        "--format",
        choices=("json", "svg"),
        default="json",
        help="Badge output format: shields.io endpoint JSON or standalone SVG (default: json).",
    )
    badge_p.add_argument(
        "--label",
        default="context-doctor",
        help="Left-side badge label (default: context-doctor).",
    )
    badge_p.add_argument(
        "--output",
        default=None,
        metavar="FILE",
        help="Optional file path to write the badge instead of stdout.",
    )

    explain_p = sub.add_parser(
        "explain",
        help="List all diagnostic rules (CD001–CD015) or explain a specific rule code.",
    )
    explain_p.add_argument(
        "code",
        nargs="?",
        default=None,
        help="Optional rule code (e.g. CD007 or CD010). Omit to list all rules.",
    )

    prof_p = sub.add_parser(
        "profile",
        help="Profile instruction/rule Markdown files section-by-section to pinpoint token bloat.",
    )
    prof_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project directory or a single Markdown file (e.g. CLAUDE.md).",
    )
    prof_p.add_argument(
        "--global",
        dest="include_global",
        action="store_true",
        help="Also include user-global instruction/rule files when profiling a directory.",
    )
    prof_p.add_argument(
        "--top",
        type=int,
        default=15,
        help="Maximum number of heaviest sections to display (default: 15).",
    )
    prof_p.add_argument(
        "--min-tokens",
        type=int,
        default=0,
        help="Only include sections with at least this many tokens (default: 0).",
    )
    prof_p.add_argument(
        "--format",
        choices=("terminal", "json", "markdown"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    prof_p.add_argument(
        "--output",
        default=None,
        metavar="FILE",
        help="Optional file path to write the rendered profile instead of stdout.",
    )

    ws_p = sub.add_parser(
        "workspace",
        help="Scan all child repositories under a workspace directory and rank startup budgets.",
    )
    ws_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Parent workspace directory containing project repositories (default: current dir).",
    )
    ws_p.add_argument(
        "--format",
        choices=("terminal", "json", "markdown"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    ws_p.add_argument(
        "--window",
        type=int,
        default=None,
        help="Model context window size in tokens (default: per-project config or 200000).",
    )
    ws_p.add_argument(
        "--include-empty",
        action="store_true",
        help="Include child directories that have no detected AI agent configs.",
    )
    ws_p.add_argument(
        "--probe-mcp",
        action="store_true",
        help="Opt-in: probe local stdio and remote HTTP/SSE MCP servers across workspace repos.",
    )
    ws_p.add_argument(
        "--probe-timeout",
        type=float,
        default=8.0,
        help="Per-server timeout in seconds when --probe-mcp is enabled (default: 8.0).",
    )
    ws_p.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit 1 if any audited child repository has an ERROR-severity diagnostic.",
    )

    init_p = sub.add_parser(
        "init",
        help="Generate a calibrated .context-doctor.toml for the repo's current startup budget.",
    )
    init_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project directory where .context-doctor.toml will be written (default: current dir).",
    )
    init_p.add_argument(
        "--headroom",
        type=int,
        default=15,
        help="Percentage headroom above current startup tokens for max_tokens (default: 15).",
    )
    init_p.add_argument(
        "--model",
        choices=tuple(MODEL_PRESETS.keys()),
        default=None,
        help="Optional model preset to seed window_tokens and price_per_m.",
    )
    init_p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing .context-doctor.toml file.",
    )

    sub.add_parser("init-ci", help="Print a ready-to-use GitHub Actions workflow YAML snippet.")

    return parser


def _render(report, fmt: str, top_n: int, price_per_m: float) -> str:
    if fmt == "json":
        return render_json(report)
    if fmt == "markdown":
        return render_markdown(report, top_n=top_n)
    if fmt == "sarif":
        return render_sarif(report)
    if fmt == "html":
        return render_html(report, price_per_m=price_per_m)
    return render_terminal(report, top_n=top_n, price_per_m=price_per_m)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)

    top_level = (
        "scan",
        "check",
        "diff",
        "fix-plan",
        "badge",
        "explain",
        "profile",
        "workspace",
        "init",
        "init-ci",
        "-h",
        "--help",
        "--version",
    )
    if not raw_args or raw_args[0] not in top_level:
        raw_args = ["scan", *raw_args]

    args = parser.parse_args(raw_args)

    if args.command == "profile":
        prof_report = profile_target(
            args.path,
            include_global=args.include_global,
            min_tokens=args.min_tokens,
        )
        if args.format == "json":
            prof_out = render_profile_json(prof_report)
        elif args.format == "markdown":
            prof_out = render_profile_markdown(prof_report, top_n=args.top)
        else:
            prof_out = render_profile_terminal(prof_report, top_n=args.top)
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(prof_out + "\n", encoding="utf-8")
        else:
            sys.stdout.write(prof_out + "\n")
        return 0

    if args.command == "workspace":
        ws_report = scan_workspace(
            args.path,
            window_tokens=args.window,
            include_empty=args.include_empty,
            probe_mcp=args.probe_mcp,
            probe_timeout=args.probe_timeout,
        )
        if args.format == "json":
            ws_out = render_workspace_json(ws_report)
        elif args.format == "markdown":
            ws_out = render_workspace_markdown(ws_report)
        else:
            ws_out = render_workspace_terminal(ws_report)
        sys.stdout.write(ws_out + "\n")
        if args.fail_on_error and ws_report.projects_with_errors > 0:
            sys.stderr.write(
                f"FAIL: {ws_report.projects_with_errors} workspace project(s) have "
                "ERROR-severity diagnostics.\n"
            )
            return 1
        return 0

    if args.command == "init":
        root = Path(args.path).expanduser().resolve()
        dest = root / ".context-doctor.toml"
        if dest.exists() and not args.force:
            sys.stderr.write(
                f"Refusing to overwrite existing {dest}. Pass --force to replace it.\n"
            )
            return 1
        preset_win, preset_price = (
            MODEL_PRESETS[args.model] if args.model else (200_000, 3.0)
        )
        baseline = scan_project(root, window_tokens=preset_win)
        headroom_mult = 1.0 + max(0, args.headroom) / 100.0
        raw_cap = int(baseline.total_startup_tokens * headroom_mult)
        # Round up to nearest 500 with a sensible minimum floor of 2,000 tokens
        calibrated_max = max(2_000, ((raw_cap + 499) // 500) * 500)
        toml_body = (
            "# Generated by `context-doctor init` — commit this file to gate PR context bloat.\n"
            f"# Current measured startup tokens: ~{baseline.total_startup_tokens:,} "
            f"(+{max(0, args.headroom)}% headroom)\n\n"
            f"max_tokens = {calibrated_max}\n"
            f"window_tokens = {preset_win}\n"
            f"price_per_m = {preset_price}\n"
            "scan_nested = true\n"
            "# ignore_rules = [\"CD006\"]\n"
            "# ignore_paths = [\"docs/*\"]\n"
        )
        dest.write_text(toml_body, encoding="utf-8")
        sys.stdout.write(
            f"Wrote {dest} (measured ~{baseline.total_startup_tokens:,} tokens -> "
            f"max_tokens = {calibrated_max:,}, window_tokens = {preset_win:,}).\n"
        )
        return 0

    if args.command == "init-ci":
        sys.stdout.write(_CI_WORKFLOW_SNIPPET)
        return 0

    if args.command == "explain":
        if args.code:
            detail = render_rule_detail(args.code)
            if detail is None:
                sys.stderr.write(f"Unknown rule code: {args.code}\n")
                return 1
            sys.stdout.write(detail + "\n")
        else:
            sys.stdout.write(render_rules_table() + "\n")
        return 0

    if args.command == "badge":
        report = scan_project(
            args.path,
            include_global=args.include_global,
            window_tokens=args.window,
        )
        rendered = (
            render_badge_svg(report, label=args.label)
            if args.format == "svg"
            else render_badge_json(report, label=args.label)
        )
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered + "\n", encoding="utf-8")
        else:
            sys.stdout.write(rendered + "\n")
        return 0

    if args.command == "diff":
        try:
            diff = diff_report_files(
                args.before, args.after, max_token_delta=args.max_token_delta
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            sys.stderr.write(f"Error: failed to read diff snapshots: {exc}\n")
            return 2
        if args.format == "json":
            rendered_diff = json.dumps(diff.to_dict(), indent=2, ensure_ascii=False)
        elif args.format == "markdown":
            rendered_diff = render_diff_markdown(diff)
        else:
            rendered_diff = render_diff_terminal(diff)
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered_diff + "\n", encoding="utf-8")
        else:
            sys.stdout.write(rendered_diff + "\n")
        if args.fail_on_regression and diff.has_regressions:
            return 1
        return 0

    if args.command == "fix-plan":
        report = scan_project(args.path, include_global=args.include_global)
        actions = build_fix_plan(report)
        if args.apply:
            outcomes = apply_fix_plan(actions, root=args.path)
            sys.stdout.write(render_apply_outcomes(outcomes) + "\n")
        else:
            sys.stdout.write(render_fix_plan(actions) + "\n")
        return 0

    cfg = load_project_config(args.path)
    schema_map: dict[str, str] = {}
    for entry in args.mcp_schema:
        if "=" not in entry:
            parser.error(f"--mcp-schema expects NAME=PATH, got {entry!r}")
        srv_name, schema_path = entry.split("=", 1)
        schema_map[srv_name.strip()] = schema_path.strip()

    preset_window, preset_price = (
        MODEL_PRESETS[args.model] if args.model else (None, None)
    )
    effective_window = args.window if args.window is not None else preset_window
    price = (
        args.price_per_m
        if args.price_per_m is not None
        else (preset_price if preset_price is not None else (cfg.price_per_m or 3.0))
    )

    report = scan_project(
        args.path,
        include_global=args.include_global,
        window_tokens=effective_window,
        probe_mcp=args.probe_mcp,
        probe_timeout=args.probe_timeout,
        mcp_schema_files=schema_map or None,
        ignore_rules=set(args.ignore_rule),
        scan_nested=False if args.no_nested else None,
    )
    output = _render(report, args.format, args.top, price)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output + "\n", encoding="utf-8")
    else:
        sys.stdout.write(output + "\n")

    if args.command == "check":
        max_tokens = (
            args.max_tokens
            if args.max_tokens is not None
            else (cfg.max_tokens if cfg.max_tokens is not None else 12_000)
        )
        over_budget = report.total_startup_tokens > max_tokens
        has_error = args.fail_on_error and any(
            d.severity is Severity.ERROR for d in report.diagnostics
        )
        has_warning = args.fail_on_warning and any(
            d.severity in (Severity.ERROR, Severity.WARNING) for d in report.diagnostics
        )
        if over_budget:
            sys.stderr.write(
                f"FAIL: Startup context ({report.total_startup_tokens:,} tokens) "
                f"exceeds --max-tokens {max_tokens:,}.\n"
            )
            return 1
        if has_error:
            sys.stderr.write("FAIL: One or more ERROR-severity diagnostics detected.\n")
            return 1
        if has_warning:
            sys.stderr.write("FAIL: One or more WARNING/ERROR diagnostics detected.\n")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
