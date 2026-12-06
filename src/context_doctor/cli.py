"""Command-line interface for context-doctor."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from context_doctor import __version__
from context_doctor.models import Severity
from context_doctor.report import render_json, render_markdown, render_terminal
from context_doctor.scanner import scan_project

_CI_WORKFLOW_SNIPPET = """name: Context Budget Check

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
      - uses: astral-sh/setup-uv@v5
      - name: Enforce startup context token budget
        run: uvx context-doctor check . --max-tokens 8000 --format markdown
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

    # Shared flags helper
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
            "--window",
            type=int,
            default=200_000,
            help="Model context window size in tokens (default: 200000).",
        )
        p.add_argument(
            "--format",
            choices=("terminal", "json", "markdown"),
            default="terminal",
            help="Output format (default: terminal).",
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
            default=3.0,
            help="Input token price per 1M tokens in USD for cost estimate (default: 3.0).",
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
        default=12_000,
        help="Maximum allowed startup tokens before exiting 1 (default: 12000).",
    )
    check_p.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Also exit 1 if any ERROR-severity diagnostic (e.g., CD007 secret leak) is present.",
    )

    sub.add_parser("init-ci", help="Print a ready-to-use GitHub Actions workflow YAML snippet.")

    return parser


def _render(report, fmt: str, top_n: int, price_per_m: float) -> str:
    if fmt == "json":
        return render_json(report)
    if fmt == "markdown":
        return render_markdown(report, top_n=top_n)
    return render_terminal(report, top_n=top_n, price_per_m=price_per_m)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)

    # Convenience: default to `scan` when invoked as `context-doctor` or `context-doctor /path`
    top_level = ("scan", "check", "init-ci", "-h", "--help", "--version")
    if not raw_args or raw_args[0] not in top_level:
        raw_args = ["scan", *raw_args]

    args = parser.parse_args(raw_args)

    if args.command == "init-ci":
        sys.stdout.write(_CI_WORKFLOW_SNIPPET)
        return 0

    report = scan_project(
        args.path,
        include_global=args.include_global,
        window_tokens=args.window,
    )
    output = _render(report, args.format, args.top, args.price_per_m)
    sys.stdout.write(output + "\n")

    if args.command == "check":
        over_budget = report.total_startup_tokens > args.max_tokens
        has_error = args.fail_on_error and any(
            d.severity is Severity.ERROR for d in report.diagnostics
        )
        if over_budget:
            sys.stderr.write(
                f"FAIL: Startup context ({report.total_startup_tokens:,} tokens) "
                f"exceeds --max-tokens {args.max_tokens:,}.\n"
            )
            return 1
        if has_error:
            sys.stderr.write("FAIL: One or more ERROR-severity diagnostics detected.\n")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
