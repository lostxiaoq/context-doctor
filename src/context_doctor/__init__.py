"""context-doctor: Audit startup token overhead across AI coding agent configs."""

from __future__ import annotations

__version__ = "0.9.0"

from context_doctor.analyzer import analyze_report
from context_doctor.badge import render_badge_json, render_badge_svg
from context_doctor.config import ProjectConfig, load_project_config
from context_doctor.diff import ReportDiff, diff_report_dicts, diff_report_files
from context_doctor.fix_plan import (
    ApplyOutcome,
    SymlinkAction,
    apply_fix_plan,
    build_fix_plan,
    render_apply_outcomes,
    render_fix_plan,
)
from context_doctor.html_report import render_html
from context_doctor.mcp_probe import (
    McpProbeResult,
    measure_tools_payload,
    probe_http_mcp,
    probe_stdio_mcp,
    sanitize_url_for_display,
)
from context_doctor.models import (
    ContextItem,
    ContextReport,
    Diagnostic,
    McpServerInfo,
    Severity,
    SkillSummary,
)
from context_doctor.profiler import (
    FileProfile,
    ProfileReport,
    SectionProfile,
    profile_markdown_text,
    profile_target,
    render_profile_json,
    render_profile_markdown,
    render_profile_terminal,
)
from context_doctor.rules import RULE_CATALOG, RuleSpec, render_rule_detail, render_rules_table
from context_doctor.sarif import render_sarif
from context_doctor.scanner import scan_project
from context_doctor.tokenizer import count_tokens, tokenizer_backend
from context_doctor.workspace import (
    WorkspaceProjectSummary,
    WorkspaceReport,
    render_workspace_json,
    render_workspace_markdown,
    render_workspace_terminal,
    scan_workspace,
)

__all__ = [
    "ApplyOutcome",
    "ContextItem",
    "ContextReport",
    "Diagnostic",
    "FileProfile",
    "McpProbeResult",
    "McpServerInfo",
    "ProfileReport",
    "ProjectConfig",
    "RULE_CATALOG",
    "ReportDiff",
    "RuleSpec",
    "SectionProfile",
    "Severity",
    "SkillSummary",
    "SymlinkAction",
    "WorkspaceProjectSummary",
    "WorkspaceReport",
    "__version__",
    "analyze_report",
    "apply_fix_plan",
    "build_fix_plan",
    "count_tokens",
    "diff_report_dicts",
    "diff_report_files",
    "load_project_config",
    "measure_tools_payload",
    "probe_http_mcp",
    "probe_stdio_mcp",
    "profile_markdown_text",
    "profile_target",
    "render_apply_outcomes",
    "render_badge_json",
    "render_badge_svg",
    "render_fix_plan",
    "render_html",
    "render_profile_json",
    "render_profile_markdown",
    "render_profile_terminal",
    "render_rule_detail",
    "render_rules_table",
    "render_sarif",
    "render_workspace_json",
    "render_workspace_markdown",
    "render_workspace_terminal",
    "sanitize_url_for_display",
    "scan_project",
    "scan_workspace",
    "tokenizer_backend",
]
