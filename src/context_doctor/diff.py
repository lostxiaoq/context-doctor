"""Before/after comparison for two saved context-doctor JSON reports."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FileDelta:
    path: str
    before_tokens: int
    after_tokens: int

    @property
    def delta(self) -> int:
        return self.after_tokens - self.before_tokens


@dataclass(frozen=True)
class ReportDiff:
    before_total: int
    after_total: int
    before_instructions: int
    after_instructions: int
    before_skills: int
    after_skills: int
    before_mcp: int
    after_mcp: int
    before_grade: str
    after_grade: str
    before_score: int
    after_score: int
    file_deltas: tuple[FileDelta, ...]
    added_diagnostics: tuple[str, ...]
    resolved_diagnostics: tuple[str, ...]

    @property
    def total_delta(self) -> int:
        return self.after_total - self.before_total

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_startup_tokens": {
                "before": self.before_total,
                "after": self.after_total,
                "delta": self.total_delta,
            },
            "instruction_tokens": {
                "before": self.before_instructions,
                "after": self.after_instructions,
                "delta": self.after_instructions - self.before_instructions,
            },
            "skill_startup_tokens": {
                "before": self.before_skills,
                "after": self.after_skills,
                "delta": self.after_skills - self.before_skills,
            },
            "mcp_startup_tokens": {
                "before": self.before_mcp,
                "after": self.after_mcp,
                "delta": self.after_mcp - self.before_mcp,
            },
            "grade": {"before": self.before_grade, "after": self.after_grade},
            "health_score": {
                "before": self.before_score,
                "after": self.after_score,
                "delta": self.after_score - self.before_score,
            },
            "file_deltas": [
                {
                    "path": f.path,
                    "before": f.before_tokens,
                    "after": f.after_tokens,
                    "delta": f.delta,
                }
                for f in self.file_deltas
            ],
            "added_diagnostics": list(self.added_diagnostics),
            "resolved_diagnostics": list(self.resolved_diagnostics),
        }


def _signed(n: int) -> str:
    return f"+{n:,}" if n > 0 else f"{n:,}"


def diff_report_dicts(before: dict[str, Any], after: dict[str, Any]) -> ReportDiff:
    bs = before.get("summary", {})
    as_ = after.get("summary", {})

    before_files = {
        i["path"]: int(i.get("tokens", 0))
        for i in before.get("items", [])
        if i.get("always_loaded", True)
    }
    after_files = {
        i["path"]: int(i.get("tokens", 0))
        for i in after.get("items", [])
        if i.get("always_loaded", True)
    }

    deltas: list[FileDelta] = []
    for path in sorted(set(before_files) | set(after_files)):
        b_tok = before_files.get(path, 0)
        a_tok = after_files.get(path, 0)
        if b_tok != a_tok:
            deltas.append(FileDelta(path=path, before_tokens=b_tok, after_tokens=a_tok))
    deltas.sort(key=lambda d: (-abs(d.delta), d.path))

    b_diags = {
        f"{d.get('code')}: {d.get('title')}" for d in before.get("diagnostics", [])
    }
    a_diags = {
        f"{d.get('code')}: {d.get('title')}" for d in after.get("diagnostics", [])
    }

    return ReportDiff(
        before_total=int(bs.get("total_startup_tokens", 0)),
        after_total=int(as_.get("total_startup_tokens", 0)),
        before_instructions=int(bs.get("instruction_tokens", 0)),
        after_instructions=int(as_.get("instruction_tokens", 0)),
        before_skills=int(bs.get("skill_startup_tokens", 0)),
        after_skills=int(as_.get("skill_startup_tokens", 0)),
        before_mcp=int(bs.get("mcp_startup_tokens", 0)),
        after_mcp=int(as_.get("mcp_startup_tokens", 0)),
        before_grade=str(bs.get("grade", "?")),
        after_grade=str(as_.get("grade", "?")),
        before_score=int(bs.get("health_score", 0)),
        after_score=int(as_.get("health_score", 0)),
        file_deltas=tuple(deltas),
        added_diagnostics=tuple(sorted(a_diags - b_diags)),
        resolved_diagnostics=tuple(sorted(b_diags - a_diags)),
    )


def diff_report_files(before_path: str | Path, after_path: str | Path) -> ReportDiff:
    before = json.loads(Path(before_path).read_text(encoding="utf-8"))
    after = json.loads(Path(after_path).read_text(encoding="utf-8"))
    return diff_report_dicts(before, after)


def render_diff_terminal(diff: ReportDiff) -> str:
    inst_delta = _signed(diff.after_instructions - diff.before_instructions)
    skill_delta = _signed(diff.after_skills - diff.before_skills)
    mcp_delta = _signed(diff.after_mcp - diff.before_mcp)
    lines = [
        (
            f"context-doctor diff  |  Grade {diff.before_grade} ({diff.before_score}) -> "
            f"{diff.after_grade} ({diff.after_score})"
        ),
        (
            f"Total startup tokens: {diff.before_total:,} -> {diff.after_total:,} "
            f"({_signed(diff.total_delta)} tok)"
        ),
        "",
        "Category Deltas:",
        (
            f"  Instructions & rules : {diff.before_instructions:>8,} -> "
            f"{diff.after_instructions:>8,} ({inst_delta})"
        ),
        (
            f"  Skill frontmatter    : {diff.before_skills:>8,} -> "
            f"{diff.after_skills:>8,} ({skill_delta})"
        ),
        (
            f"  MCP tool schemas     : {diff.before_mcp:>8,} -> "
            f"{diff.after_mcp:>8,} ({mcp_delta})"
        ),
    ]
    if diff.file_deltas:
        lines.append("")
        lines.append("Changed Always-Loaded Files:")
        for fd in diff.file_deltas[:10]:
            lines.append(
                f"  {_signed(fd.delta):>8} tok  {fd.path} "
                f"({fd.before_tokens:,} -> {fd.after_tokens:,})"
            )
    if diff.resolved_diagnostics:
        lines.append("")
        lines.append("Resolved Diagnostics:")
        for item in diff.resolved_diagnostics:
            lines.append(f"  - {item}")
    if diff.added_diagnostics:
        lines.append("")
        lines.append("New Diagnostics:")
        for item in diff.added_diagnostics:
            lines.append(f"  + {item}")
    return "\n".join(lines)


def render_diff_markdown(diff: ReportDiff) -> str:
    lines = [
        (
            f"## context-doctor Diff — Grade **{diff.before_grade}** -> "
            f"**{diff.after_grade}** ({_signed(diff.total_delta)} tokens)"
        ),
        "",
        "| Category | Before | After | Delta |",
        "|---|---:|---:|---:|",
        (
            f"| Always-loaded instructions | {diff.before_instructions:,} | "
            f"{diff.after_instructions:,} | "
            f"{_signed(diff.after_instructions - diff.before_instructions)} |"
        ),
        (
            f"| Skill startup metadata | {diff.before_skills:,} | "
            f"{diff.after_skills:,} | {_signed(diff.after_skills - diff.before_skills)} |"
        ),
        (
            f"| MCP tool schemas | {diff.before_mcp:,} | "
            f"{diff.after_mcp:,} | {_signed(diff.after_mcp - diff.before_mcp)} |"
        ),
        (
            f"| **Total startup tokens** | **{diff.before_total:,}** | "
            f"**{diff.after_total:,}** | **{_signed(diff.total_delta)}** |"
        ),
        "",
    ]
    if diff.file_deltas:
        lines.extend(
            [
                "### Changed Files",
                "",
                "| File | Before | After | Delta |",
                "|---|---:|---:|---:|",
            ]
        )
        for fd in diff.file_deltas[:10]:
            lines.append(
                f"| `{fd.path}` | {fd.before_tokens:,} | {fd.after_tokens:,} | "
                f"{_signed(fd.delta)} |"
            )
        lines.append("")
    if diff.resolved_diagnostics:
        lines.append("### Resolved Diagnostics")
        for item in diff.resolved_diagnostics:
            lines.append(f"- ✅ {item}")
        lines.append("")
    if diff.added_diagnostics:
        lines.append("### New Diagnostics")
        for item in diff.added_diagnostics:
            lines.append(f"- ⚠️ {item}")
        lines.append("")
    return "\n".join(lines)
