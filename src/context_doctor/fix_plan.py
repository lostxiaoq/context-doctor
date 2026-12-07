"""Dedup fix-plan generator and verified opt-in symlink applier."""

from __future__ import annotations

import hashlib
import os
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


@dataclass(frozen=True)
class ApplyOutcome:
    action: SymlinkAction
    applied: bool
    note: str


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


def _norm_hash(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _resolve_display(display: str, root: Path, home: Path) -> Path:
    if display.startswith("~/"):
        return home / display[2:]
    p = Path(display)
    return p if p.is_absolute() else (root / p)


def apply_fix_plan(
    actions: list[SymlinkAction],
    *,
    root: str | Path = ".",
    home_dir: str | Path | None = None,
) -> list[ApplyOutcome]:
    """Safely apply instruction-file symlink actions after re-verifying identical content hashes.

    Directory-level skill actions are intentionally skipped (never runs recursive deletes).
    """
    root_path = Path(root).expanduser().resolve()
    home_path = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()
    outcomes: list[ApplyOutcome] = []

    for act in actions:
        if act.kind != "instruction":
            outcomes.append(
                ApplyOutcome(
                    action=act,
                    applied=False,
                    note="Skipped skill directory (review & run manual command to avoid rm -rf).",
                )
            )
            continue

        can_path = _resolve_display(act.canonical, root_path, home_path)
        dup_path = _resolve_display(act.duplicate, root_path, home_path)
        if not can_path.is_file() or not dup_path.is_file():
            outcomes.append(
                ApplyOutcome(action=act, applied=False, note="Skipped: file missing on disk.")
            )
            continue
        if dup_path.is_symlink():
            outcomes.append(
                ApplyOutcome(action=act, applied=False, note="Skipped: already a symlink.")
            )
            continue
        if can_path.resolve() == dup_path.resolve():
            outcomes.append(
                ApplyOutcome(action=act, applied=False, note="Skipped: same target path.")
            )
            continue
        if _norm_hash(can_path) != _norm_hash(dup_path):
            outcomes.append(
                ApplyOutcome(
                    action=act,
                    applied=False,
                    note="Refused: file contents diverged since scan.",
                )
            )
            continue

        rel_target = os.path.relpath(can_path, dup_path.parent)
        tmp_link = dup_path.parent / f".{dup_path.name}.cd-link.tmp"
        try:
            if tmp_link.exists() or tmp_link.is_symlink():
                tmp_link.unlink()
            os.symlink(rel_target, tmp_link)
            os.replace(tmp_link, dup_path)
        except OSError as exc:
            if tmp_link.is_symlink():
                tmp_link.unlink(missing_ok=True)
            outcomes.append(
                ApplyOutcome(
                    action=act,
                    applied=False,
                    note=f"Failed to create symlink: {exc.__class__.__name__}",
                )
            )
            continue

        outcomes.append(
            ApplyOutcome(
                action=act,
                applied=True,
                note=f"Linked {act.duplicate} -> {rel_target}",
            )
        )
    return outcomes


def render_apply_outcomes(outcomes: list[ApplyOutcome]) -> str:
    if not outcomes:
        return "No duplicate instructions or skills found — nothing to apply."
    applied_cnt = sum(1 for o in outcomes if o.applied)
    saved = sum(o.action.estimated_savings for o in outcomes if o.applied)
    lines = [
        f"context-doctor fix-plan --apply: {applied_cnt}/{len(outcomes)} applied "
        f"(reclaimed ~{saved:,} startup tok)",
        "",
    ]
    for o in outcomes:
        tag = "APPLIED" if o.applied else "SKIPPED"
        lines.append(f"  [{tag}] {o.action.duplicate} -> {o.action.canonical} ({o.note})")
    return "\n".join(lines)
