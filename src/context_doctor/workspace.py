"""Multi-repository workspace scanner for comparing context budgets across projects."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from context_doctor.models import Severity
from context_doctor.scanner import scan_project

_SKIP_WORKSPACE_DIRS: frozenset[str] = frozenset(
    {
        "node_modules",
        "__pycache__",
        "venv",
        "dist",
        "build",
        "target",
        "vendor",
    }
)


@dataclass(frozen=True)
class WorkspaceProjectSummary:
    """Compact context-health snapshot for one repository inside a workspace."""

    name: str
    path: str
    startup_tokens: int
    lazy_tokens: int
    mcp_count: int
    skill_count: int
    errors: int
    warnings: int
    health_score: int
    grade: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "startup_tokens": self.startup_tokens,
            "lazy_tokens": self.lazy_tokens,
            "mcp_count": self.mcp_count,
            "skill_count": self.skill_count,
            "errors": self.errors,
            "warnings": self.warnings,
            "health_score": self.health_score,
            "grade": self.grade,
        }


@dataclass
class WorkspaceReport:
    """Comparative context-budget leaderboard across child projects in a workspace."""

    workspace_root: str
    projects: list[WorkspaceProjectSummary] = field(default_factory=list)

    @property
    def total_startup_tokens(self) -> int:
        return sum(p.startup_tokens for p in self.projects)

    @property
    def projects_with_errors(self) -> int:
        return sum(1 for p in self.projects if p.errors > 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_root": self.workspace_root,
            "summary": {
                "project_count": len(self.projects),
                "total_startup_tokens": self.total_startup_tokens,
                "projects_with_errors": self.projects_with_errors,
            },
            "projects": [p.to_dict() for p in self.projects],
        }


def scan_workspace(
    root: str | Path = ".",
    *,
    window_tokens: int | None = None,
    include_empty: bool = False,
    probe_mcp: bool = False,
    probe_timeout: float = 8.0,
) -> WorkspaceReport:
    """Scan immediate child directories of ``root`` and rank them by startup context tax."""
    workspace_path = Path(root).expanduser().resolve()
    summaries: list[WorkspaceProjectSummary] = []

    if workspace_path.is_dir():
        for child in sorted(workspace_path.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir():
                continue
            if child.name.startswith(".") or child.name in _SKIP_WORKSPACE_DIRS:
                continue
            report = scan_project(
                child,
                include_global=False,
                window_tokens=window_tokens,
                probe_mcp=probe_mcp,
                probe_timeout=probe_timeout,
            )
            has_agent_config = bool(report.items or report.skills or report.mcp_servers)
            if not include_empty and not has_agent_config:
                continue
            errors = sum(1 for d in report.diagnostics if d.severity is Severity.ERROR)
            warnings = sum(1 for d in report.diagnostics if d.severity is Severity.WARNING)
            summaries.append(
                WorkspaceProjectSummary(
                    name=child.name,
                    path=child.name,
                    startup_tokens=report.total_startup_tokens,
                    lazy_tokens=report.lazy_item_tokens + report.skill_lazy_tokens,
                    mcp_count=len([m for m in report.mcp_servers if not m.disabled]),
                    skill_count=len(report.skills),
                    errors=errors,
                    warnings=warnings,
                    health_score=report.health_score,
                    grade=report.grade,
                )
            )

    summaries.sort(key=lambda p: (-p.startup_tokens, -p.errors, p.name.lower()))
    return WorkspaceReport(workspace_root=str(workspace_path), projects=summaries)


def render_workspace_json(report: WorkspaceReport) -> str:
    """Render a workspace audit as formatted JSON."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_workspace_terminal(report: WorkspaceReport) -> str:
    """Render a comparative terminal table across workspace repositories."""
    lines = [
        f"context-doctor workspace — {report.workspace_root}",
        (
            f"Projects: {len(report.projects)}  |  "
            f"Combined startup: ~{report.total_startup_tokens:,} tok  |  "
            f"With errors: {report.projects_with_errors}"
        ),
        "",
    ]
    if not report.projects:
        lines.append("No child repositories with AI agent configs found (pass --include-empty).")
        return "\n".join(lines)

    name_w = max(12, min(32, max(len(p.name) for p in report.projects)))
    header = (
        f"  {'Project':<{name_w}}  {'Grade':<5}  {'Startup':>10}  "
        f"{'MCPs':>4}  {'Skills':>6}  {'Err':>3}  {'Warn':>4}"
    )
    lines.append(header)
    lines.append("  " + "-" * (len(header) - 2))
    for p in report.projects:
        label = p.name if len(p.name) <= name_w else p.name[: name_w - 1] + "…"
        lines.append(
            f"  {label:<{name_w}}  {p.grade:<5}  {p.startup_tokens:>10,}  "
            f"{p.mcp_count:>4}  {p.skill_count:>6}  {p.errors:>3}  {p.warnings:>4}"
        )
    return "\n".join(lines)


def render_workspace_markdown(report: WorkspaceReport) -> str:
    """Render a Markdown table summarizing context budgets across workspace projects."""
    lines = [
        "## context-doctor Workspace Report",
        "",
        (
            f"- **Workspace**: `{report.workspace_root}`\n"
            f"- **Projects audited**: {len(report.projects)} "
            f"(combined startup: **~{report.total_startup_tokens:,} tokens**, "
            f"projects with errors: **{report.projects_with_errors}**)"
        ),
        "",
    ]
    if not report.projects:
        lines.append("_No child repositories with AI agent configurations detected._")
        return "\n".join(lines)

    lines.append("| Project | Grade | Startup Tokens | Active MCPs | Skills | Errors | Warnings |")
    lines.append("| :--- | :---: | ---: | ---: | ---: | ---: | ---: |")
    for p in report.projects:
        lines.append(
            f"| `{p.name}` | **{p.grade}** ({p.health_score}) | {p.startup_tokens:,} | "
            f"{p.mcp_count} | {p.skill_count} | {p.errors} | {p.warnings} |"
        )
    return "\n".join(lines)
