"""context-doctor: Audit startup token overhead across AI coding agent configs."""

from __future__ import annotations

from context_doctor.analyzer import analyze_report
from context_doctor.models import (
    ContextItem,
    ContextReport,
    Diagnostic,
    McpServerInfo,
    Severity,
    SkillSummary,
)
from context_doctor.scanner import scan_project
from context_doctor.tokenizer import count_tokens, tokenizer_backend

__all__ = [
    "ContextItem",
    "ContextReport",
    "Diagnostic",
    "McpServerInfo",
    "Severity",
    "SkillSummary",
    "analyze_report",
    "count_tokens",
    "scan_project",
    "tokenizer_backend",
]

__version__ = "0.1.0"
