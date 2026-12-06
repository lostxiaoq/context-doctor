"""Data models for context-doctor reports and diagnostics."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class ContextItem:
    """A single always-loaded or lazy-loaded instruction/rule file."""

    path: str
    scope: str  # "project" | "global"
    # e.g. "claude" | "codex" | "cursor" | "gemini" | "copilot" | "windsurf" | "cline" | "generic"
    harness: str
    category: str  # "instructions" | "rules" | "commands"
    always_loaded: bool
    bytes_size: int
    lines: int
    tokens: int
    content_hash: str
    code_block_lines: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SkillSummary:
    """A discovered agent skill (SKILL.md) split into startup metadata vs lazy body."""

    name: str
    path: str
    scope: str  # "project" | "global"
    harness: str
    description_tokens: int
    body_tokens: int
    total_tokens: int
    content_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class McpServerInfo:
    """Sanitized metadata for a configured MCP server (never stores secrets or env values)."""

    name: str
    source_path: str
    scope: str  # "project" | "global"
    harness: str
    transport: str  # "stdio" | "http" | "sse" | "unknown"
    command_hint: str  # basename of executable or redacted host label
    disabled: bool
    estimated_tools: int
    estimated_tokens: int
    token_source: str  # "live-probe" | "schema-file" | "catalog" | "default-heuristic" | "disabled"
    top_tools: tuple[tuple[str, int], ...] = ()
    probe_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["top_tools"] = [{"name": n, "tokens": t} for n, t in self.top_tools]
        return data


@dataclass(frozen=True)
class Diagnostic:
    """An actionable audit finding with a stable rule code."""

    code: str
    severity: Severity
    title: str
    message: str
    suggestion: str
    path: str | None = None
    estimated_savings: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        return data


@dataclass
class ContextReport:
    """Aggregated audit report for a workspace (and optional user global configs)."""

    root: str
    include_global: bool
    window_tokens: int
    tokenizer: str
    items: list[ContextItem] = field(default_factory=list)
    skills: list[SkillSummary] = field(default_factory=list)
    mcp_servers: list[McpServerInfo] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def instruction_tokens(self) -> int:
        return sum(i.tokens for i in self.items if i.always_loaded)

    @property
    def lazy_item_tokens(self) -> int:
        return sum(i.tokens for i in self.items if not i.always_loaded)

    @property
    def skill_startup_tokens(self) -> int:
        # Skill name + frontmatter description + minimal wrapper (~12 tokens per skill)
        return sum(s.description_tokens + 12 for s in self.skills)

    @property
    def skill_lazy_tokens(self) -> int:
        return sum(s.body_tokens for s in self.skills)

    @property
    def mcp_startup_tokens(self) -> int:
        return sum(m.estimated_tokens for m in self.mcp_servers if not m.disabled)

    @property
    def total_startup_tokens(self) -> int:
        return self.instruction_tokens + self.skill_startup_tokens + self.mcp_startup_tokens

    @property
    def window_utilization_pct(self) -> float:
        if self.window_tokens <= 0:
            return 0.0
        return round((self.total_startup_tokens / self.window_tokens) * 100.0, 2)

    @property
    def health_score(self) -> int:
        score = 100
        # Penalize startup window consumption
        pct = self.window_utilization_pct
        if pct > 5:
            score -= min(40, int((pct - 5) * 1.5))
        # Penalize findings
        for d in self.diagnostics:
            if d.severity is Severity.ERROR:
                score -= 15
            elif d.severity is Severity.WARNING:
                score -= 7
            elif d.severity is Severity.INFO:
                score -= 2
        return max(0, min(100, score))

    @property
    def grade(self) -> str:
        s = self.health_score
        if s >= 90:
            return "A"
        if s >= 80:
            return "B"
        if s >= 65:
            return "C"
        if s >= 50:
            return "D"
        return "F"

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "include_global": self.include_global,
            "window_tokens": self.window_tokens,
            "tokenizer": self.tokenizer,
            "summary": {
                "instruction_tokens": self.instruction_tokens,
                "skill_startup_tokens": self.skill_startup_tokens,
                "mcp_startup_tokens": self.mcp_startup_tokens,
                "total_startup_tokens": self.total_startup_tokens,
                "lazy_item_tokens": self.lazy_item_tokens,
                "skill_lazy_tokens": self.skill_lazy_tokens,
                "window_utilization_pct": self.window_utilization_pct,
                "health_score": self.health_score,
                "grade": self.grade,
                "active_mcp_servers": sum(1 for m in self.mcp_servers if not m.disabled),
                "total_skills": len(self.skills),
                "total_files": len(self.items),
            },
            "items": [i.to_dict() for i in self.items],
            "skills": [s.to_dict() for s in self.skills],
            "mcp_servers": [m.to_dict() for m in self.mcp_servers],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }
