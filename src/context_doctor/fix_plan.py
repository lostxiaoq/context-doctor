"""Read-only dedup fix-plan generator (never mutates files on disk)."""

from __future__ import annotations

import shlex
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from context_doctor.models import ContextReport


@dataclass(frozen=True)
class SymlinkAction:
    kind: str  # "instruction" | "skill"
    canonical: str
    duplicate: str
    estimated_savings: int
    command: str


def build_fix_plan(report: ContextReport) -> list[SymlinkAction]:
    """Generate safe, reviewable symlink commands to deduplicate instructions and skills."""
    actions: list[SymlinkAction] = []

    # 1. Duplicate always-loaded instruction files (exact normalized content hash)
    files_by_hash: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for item in report.items:
        if item.always_loaded and item.tokens >= 100:
            files_by_hash[item.content_hash].append((item.path, item.tokens))

    for group in files_by_hash.values():
        if len(group) <= 1:
            continue
        # Prefer AGENTS.md or CLAUDE.md as canonical when present
        group_sorted = sorted(
            group,
            key=lambda pair: (
                0 if pair[0] == "AGENTS.md" else (1 if pair[0] == "CLAUDE.md" else 2),
                pair[0],
            ),
        )
        canonical, tok = group_sorted[0]
        for dup, _ in group_sorted[1:]:
            cmd = f"ln -sfn {shlex.quote(canonical)} {shlex.quote(dup)}"
            actions.append(
                SymlinkAction(
                    kind="instruction",
                    canonical=canonical,
                    duplicate=dup,
                    estimated_savings=tok,
                    command=cmd,
                )
            )

    # 2. Duplicate skills across harness directories (by content hash or skill name)
    skills_by_key: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for skill in report.skills:
        key = skill.content_hash or skill.name.lower()
        skills_by_key[key].append((skill.path, skill.description_tokens + 12))

    seen_pairs: set[tuple[str, str]] = set()
    for group in skills_by_key.values():
        if len(group) <= 1:
            continue
        group_sorted = sorted(group, key=lambda pair: pair[0])
        canonical_file, tok = group_sorted[0]
        canonical_dir = str(Path(canonical_file).parent)
        for dup_file, _ in group_sorted[1:]:
            dup_dir = str(Path(dup_file).parent)
            if dup_dir == canonical_dir or (canonical_dir, dup_dir) in seen_pairs:
                continue
            seen_pairs.add((canonical_dir, dup_dir))
            q_dup = shlex.quote(dup_dir)
            q_can = shlex.quote(canonical_dir)
            cmd = f"rm -rf {q_dup} && ln -sfn {q_can} {q_dup}"
            actions.append(
                SymlinkAction(
                    kind="skill",
                    canonical=canonical_dir,
                    duplicate=dup_dir,
                    estimated_savings=tok,
                    command=cmd,
                )
            )

    actions.sort(key=lambda a: (-a.estimated_savings, a.duplicate))
    return actions


def render_fix_plan(actions: list[SymlinkAction]) -> str:
    if not actions:
        return "No duplicate instructions or skills found — nothing to consolidate."

    total_savings = sum(a.estimated_savings for a in actions)
    lines = [
        f"context-doctor fix-plan (dry-run only — {len(actions)} dedup action(s), "
        f"est. ~{total_savings:,} tok savings)",
        "Review carefully before executing any command:",
        "",
    ]
    for idx, act in enumerate(actions, start=1):
        lines.append(
            f"# {idx}. [{act.kind}] consolidate {act.duplicate} -> {act.canonical} "
            f"(~{act.estimated_savings:,} tok)"
        )
        lines.append(act.command)
    return "\n".join(lines)
