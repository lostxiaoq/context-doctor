"""Renderers for terminal, JSON, and GitHub-flavored Markdown reports."""

from __future__ import annotations

import json

from context_doctor.models import ContextReport, Severity


def _bar(fraction: float, width: int = 24) -> str:
    clamped = max(0.0, min(1.0, fraction))
    filled = int(round(clamped * width))
    return "█" * filled + "░" * (width - filled)


def _estimate_100_turn_cost(tokens: int, price_per_million: float = 3.0) -> tuple[float, float]:
    """Return (uncached_usd, cached_read_usd) for 100 turns of startup overhead.

    Default assumes $3.00 / 1M input tokens (frontier coding model) and 10% cached read rate.
    """
    uncached = (tokens * 100 / 1_000_000) * price_per_million
    cached = uncached * 0.10
    return uncached, cached


def render_json(report: ContextReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_terminal(report: ContextReport, *, top_n: int = 10, price_per_m: float = 3.0) -> str:
    lines: list[str] = []
    lines.append(f"context-doctor  |  Grade {report.grade} ({report.health_score}/100)")
    scope_label = "project + global" if report.include_global else "project only"
    lines.append(f"Root: {report.root}  (scope: {scope_label})")
    lines.append(f"Tokenizer: {report.tokenizer}")
    lines.append("")

    total = report.total_startup_tokens
    pct = report.window_utilization_pct
    lines.append(
        f"Startup Context Budget: {total:,} / {report.window_tokens:,} tokens ({pct:.2f}%)"
    )
    lines.append(f"[{_bar(total / report.window_tokens if report.window_tokens else 0.0, 32)}]")

    uncached, cached = _estimate_100_turn_cost(total, price_per_m)
    lines.append(
        f"Estimated overhead per 100 turns (@ ${price_per_m:.2f}/1M): "
        f"~${cached:.2f} (cached) / ~${uncached:.2f} (uncached)"
    )
    lines.append("")

    # Breakdown table
    categories = [
        ("Always-loaded instructions & rules", report.instruction_tokens),
        ("Skill startup metadata (frontmatter)", report.skill_startup_tokens),
        ("Active MCP tool schemas (estimated)", report.mcp_startup_tokens),
    ]
    lines.append("Breakdown:")
    denom = max(1, total)
    for label, tok in categories:
        share = (tok / denom) * 100.0 if total else 0.0
        lines.append(f"  {label:<38} {tok:>8,} tok  ({share:5.1f}%)  {_bar(tok / denom, 14)}")

    lazy_total = report.lazy_item_tokens + report.skill_lazy_tokens
    if lazy_total > 0:
        lines.append(
            f"  {'On-demand / lazy context (not at boot)':<38} {lazy_total:>8,} tok  (lazy)"
        )
    lines.append("")

    # Top instruction files
    always_items = [i for i in report.items if i.always_loaded]
    if always_items:
        lines.append(f"Top Always-Loaded Files ({len(always_items)} total):")
        for item in always_items[:top_n]:
            lines.append(
                f"  {item.tokens:>7,} tok  [{item.harness:<8} {item.scope:<7}]  "
                f"{item.path} ({item.lines} lines)"
            )
        lines.append("")

    # Nested monorepo instructions (loaded lazily per directory)
    nested_items = [i for i in report.items if i.category == "nested-instructions"]
    if nested_items:
        lines.append(f"Nested Monorepo Instructions ({len(nested_items)} on-demand):")
        for item in nested_items[:top_n]:
            lines.append(
                f"  {item.tokens:>7,} tok  [{item.harness:<8} nested ]  "
                f"{item.path} ({item.lines} lines)"
            )
        lines.append("")

    # Active MCP servers
    active_mcps = [m for m in report.mcp_servers if not m.disabled]
    if active_mcps:
        lines.append(f"Active MCP Servers ({len(active_mcps)} enabled):")
        for srv in active_mcps[:top_n]:
            exact = srv.token_source in ("live-probe", "schema-file")
            prefix = " " if exact else "~"
            tag = "exact" if exact else "est"
            tok_col = f"{prefix}{srv.estimated_tokens:>6,} tok"
            meta_col = f"[{srv.harness:<11} {srv.transport:<5}]"
            lines.append(
                f"  {tok_col}  {meta_col}  {srv.name} ({srv.command_hint}, "
                f"{'' if exact else '~'}{srv.estimated_tools} tools, {tag})"
            )
            if srv.top_tools:
                top_str = ", ".join(f"{n}={t}" for n, t in srv.top_tools[:3])
                lines.append(f"             heaviest tools: {top_str}")
            elif srv.probe_error:
                lines.append(f"             probe note: {srv.probe_error} (fell back to estimate)")
        lines.append("")

    # Skills summary
    if report.skills:
        lines.append(
            f"Discovered Skills ({len(report.skills)} total, "
            f"{report.skill_startup_tokens:,} startup / "
            f"{report.skill_lazy_tokens:,} lazy body tok):"
        )
        for skill in report.skills[: min(5, top_n)]:
            lines.append(
                f"  {skill.description_tokens:>5,} desc tok  (body {skill.body_tokens:>6,})  "
                f"{skill.name}  [{skill.harness} {skill.scope}]"
            )
        lines.append("")

    # Diagnostics
    if report.diagnostics:
        lines.append(f"Diagnostics ({len(report.diagnostics)}):")
        badge_map = {
            Severity.ERROR: "ERROR",
            Severity.WARNING: "WARN ",
            Severity.INFO: "INFO ",
        }
        for d in report.diagnostics:
            savings = f"  (save ~{d.estimated_savings:,} tok)" if d.estimated_savings else ""
            lines.append(f"  [{badge_map[d.severity]}] {d.code} {d.title}{savings}")
            lines.append(f"          {d.message}")
            lines.append(f"          Fix: {d.suggestion}")
    else:
        lines.append("Diagnostics: No issues found. Your startup context is lean.")

    return "\n".join(lines)


def render_markdown(report: ContextReport, *, top_n: int = 8) -> str:
    """Render a compact Markdown report suitable for GitHub PR comments."""
    active_mcp_count = sum(1 for m in report.mcp_servers if not m.disabled)
    lines: list[str] = [
        f"## context-doctor Report — Grade **{report.grade}** ({report.health_score}/100)",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Always-loaded instructions & rules | {report.instruction_tokens:,} tokens |",
        (
            f"| Skill startup metadata ({len(report.skills)} skills) | "
            f"{report.skill_startup_tokens:,} tokens |"
        ),
        (
            f"| Active MCP tool schemas ({active_mcp_count} servers, est.) | "
            f"{report.mcp_startup_tokens:,} tokens |"
        ),
        (
            f"| **Total startup overhead** | **{report.total_startup_tokens:,} tokens** "
            f"({report.window_utilization_pct:.2f}% of {report.window_tokens:,}) |"
        ),
        "",
    ]

    always_items = [i for i in report.items if i.always_loaded]
    if always_items:
        lines.extend(
            [
                "### Top Always-Loaded Files",
                "",
                "| File | Harness | Scope | Tokens | Lines |",
                "|---|---|---|---:|---:|",
            ]
        )
        for item in always_items[:top_n]:
            row = (
                f"| `{item.path}` | {item.harness} | {item.scope} | "
                f"{item.tokens:,} | {item.lines} |"
            )
            lines.append(row)
        lines.append("")

    nested_items = [i for i in report.items if i.category == "nested-instructions"]
    if nested_items:
        lines.extend(
            [
                "### Nested Monorepo Instructions (On-Demand)",
                "",
                "| File | Harness | Tokens | Lines |",
                "|---|---|---:|---:|",
            ]
        )
        for item in nested_items[:top_n]:
            lines.append(f"| `{item.path}` | {item.harness} | {item.tokens:,} | {item.lines} |")
        lines.append("")

    if report.diagnostics:
        lines.append("### Diagnostics")
        lines.append("")
        for d in report.diagnostics:
            sev = d.severity.value.upper()
            save = f" (~{d.estimated_savings:,} tok savings)" if d.estimated_savings else ""
            lines.append(
                f"- **[{sev}] `{d.code}` {d.title}**{save}: {d.message} — _{d.suggestion}_"
            )
        lines.append("")
    else:
        lines.append("No context bloat issues detected.")

    return "\n".join(lines)
