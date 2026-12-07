"""Section-level Markdown token profiler for instruction & rule files.

Breaks down ``CLAUDE.md``, ``AGENTS.md``, ``GEMINI.md``, and rule files by
Markdown heading (while ignoring ``#`` comments inside fenced code blocks) so
developers see exactly which sections consume startup context tokens.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from context_doctor.scanner import scan_project
from context_doctor.tokenizer import count_tokens

_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


@dataclass(frozen=True)
class SectionProfile:
    """Token and line breakdown for one Markdown heading section."""

    file: str
    heading: str
    level: int
    start_line: int
    end_line: int
    lines: int
    tokens: int
    code_tokens: int
    share_of_file_pct: float
    share_of_total_pct: float = 0.0

    @property
    def code_pct(self) -> float:
        return round((self.code_tokens / self.tokens) * 100.0, 1) if self.tokens else 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "heading": self.heading,
            "level": self.level,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "lines": self.lines,
            "tokens": self.tokens,
            "code_tokens": self.code_tokens,
            "code_pct": self.code_pct,
            "share_of_file_pct": self.share_of_file_pct,
            "share_of_total_pct": self.share_of_total_pct,
        }


@dataclass(frozen=True)
class FileProfile:
    """Section breakdown for a single instruction or rule file."""

    file: str
    total_tokens: int
    code_tokens: int
    lines: int
    sections: tuple[SectionProfile, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "total_tokens": self.total_tokens,
            "code_tokens": self.code_tokens,
            "lines": self.lines,
            "sections": [s.to_dict() for s in self.sections],
        }


@dataclass(frozen=True)
class ProfileReport:
    """Aggregate section-level token profile across one file or a project."""

    root: str
    total_files: int
    total_tokens: int
    total_code_tokens: int
    files: tuple[FileProfile, ...]
    top_sections: tuple[SectionProfile, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "root": self.root,
            "total_files": self.total_files,
            "total_tokens": self.total_tokens,
            "total_code_tokens": self.total_code_tokens,
            "code_pct": (
                round((self.total_code_tokens / self.total_tokens) * 100.0, 1)
                if self.total_tokens
                else 0.0
            ),
            "top_sections": [s.to_dict() for s in self.top_sections],
            "files": [f.to_dict() for f in self.files],
        }


def profile_markdown_text(text: str, file_label: str) -> FileProfile:
    """Split a Markdown document into heading sections and count tokens per section."""
    clean = text[1:] if text.startswith("\ufeff") else text
    raw_lines = clean.splitlines()
    if not raw_lines:
        return FileProfile(file=file_label, total_tokens=0, code_tokens=0, lines=0, sections=())

    # Raw buckets: (heading, level, start_line, end_line, all_lines, code_lines)
    buckets: list[tuple[str, int, int, int, list[str], list[str]]] = []

    idx = 0
    # Detect optional YAML frontmatter at top of file
    if raw_lines[0].strip() == "---":
        fm_end: int | None = None
        for i in range(1, min(len(raw_lines), 120)):
            if raw_lines[i].strip() == "---":
                fm_end = i
                break
        if fm_end is not None:
            fm_lines = raw_lines[0 : fm_end + 1]
            buckets.append(("(frontmatter)", 0, 1, fm_end + 1, fm_lines, []))
            idx = fm_end + 1

    cur_heading = "(preamble)"
    cur_level = 0
    cur_start = idx + 1
    cur_lines: list[str] = []
    cur_code_lines: list[str] = []

    fence_char: str | None = None
    fence_len = 0

    def _flush(end_line: int) -> None:
        if any(line.strip() for line in cur_lines):
            buckets.append(
                (cur_heading, cur_level, cur_start, end_line, list(cur_lines), list(cur_code_lines))
            )

    for line_idx in range(idx, len(raw_lines)):
        lineno = line_idx + 1
        line = raw_lines[line_idx]

        # Track fenced code blocks so `# comments` inside code are not treated as headings
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            ch = marker[0]
            if fence_char is None:
                fence_char = ch
                fence_len = len(marker)
                cur_lines.append(line)
                cur_code_lines.append(line)
                continue
            if ch == fence_char and len(marker) >= fence_len and line.strip() == marker:
                fence_char = None
                fence_len = 0
                cur_lines.append(line)
                cur_code_lines.append(line)
                continue

        if fence_char is not None:
            cur_lines.append(line)
            cur_code_lines.append(line)
            continue

        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match:
            _flush(lineno - 1)
            hashes, title = heading_match.group(1), heading_match.group(2).strip()
            cur_heading = f"{hashes} {title}"
            cur_level = len(hashes)
            cur_start = lineno
            cur_lines = [line]
            cur_code_lines = []
        else:
            if not cur_lines:
                cur_start = lineno
            cur_lines.append(line)

    _flush(len(raw_lines))

    raw_sections: list[tuple[str, int, int, int, int, int, int]] = []
    for heading, level, start_line, end_line, sec_lines, sec_code_lines in buckets:
        sec_text = "\n".join(sec_lines)
        code_text = "\n".join(sec_code_lines)
        toks = count_tokens(sec_text)
        code_toks = min(toks, count_tokens(code_text)) if code_text else 0
        raw_sections.append(
            (heading, level, start_line, end_line, len(sec_lines), toks, code_toks)
        )

    total_tokens = sum(r[5] for r in raw_sections)
    total_code_tokens = sum(r[6] for r in raw_sections)

    sections = tuple(
        SectionProfile(
            file=file_label,
            heading=heading,
            level=level,
            start_line=start_line,
            end_line=end_line,
            lines=line_count,
            tokens=toks,
            code_tokens=code_toks,
            share_of_file_pct=round((toks / total_tokens) * 100.0, 1) if total_tokens else 0.0,
        )
        for heading, level, start_line, end_line, line_count, toks, code_toks in raw_sections
    )

    return FileProfile(
        file=file_label,
        total_tokens=total_tokens,
        code_tokens=total_code_tokens,
        lines=len(raw_lines),
        sections=sections,
    )


def profile_target(
    target: str | Path = ".",
    *,
    include_global: bool = False,
    min_tokens: int = 0,
) -> ProfileReport:
    """Profile a single Markdown file or all discovered instruction/rule files in a project."""
    root = Path(target).expanduser().resolve()
    file_entries: list[tuple[Path, str]] = []

    if root.is_file():
        file_entries.append((root, root.name))
    else:
        report = scan_project(root, include_global=include_global)
        seen: set[Path] = set()
        for item in report.items:
            if item.category not in ("instructions", "rules"):
                continue
            p = Path(item.path)
            if not p.is_absolute():
                p = root / p
            try:
                resolved = p.resolve()
            except OSError:
                continue
            if resolved in seen or not resolved.is_file():
                continue
            seen.add(resolved)
            try:
                label = resolved.relative_to(root).as_posix()
            except ValueError:
                label = item.path
            file_entries.append((resolved, label))

    raw_profiles: list[FileProfile] = []
    for path, label in file_entries:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        raw_profiles.append(profile_markdown_text(text, label))

    grand_total = sum(fp.total_tokens for fp in raw_profiles)
    grand_code = sum(fp.code_tokens for fp in raw_profiles)

    final_files: list[FileProfile] = []
    all_sections: list[SectionProfile] = []
    for fp in raw_profiles:
        updated_secs = tuple(
            SectionProfile(
                file=s.file,
                heading=s.heading,
                level=s.level,
                start_line=s.start_line,
                end_line=s.end_line,
                lines=s.lines,
                tokens=s.tokens,
                code_tokens=s.code_tokens,
                share_of_file_pct=s.share_of_file_pct,
                share_of_total_pct=(
                    round((s.tokens / grand_total) * 100.0, 1) if grand_total else 0.0
                ),
            )
            for s in fp.sections
        )
        final_files.append(
            FileProfile(
                file=fp.file,
                total_tokens=fp.total_tokens,
                code_tokens=fp.code_tokens,
                lines=fp.lines,
                sections=updated_secs,
            )
        )
        all_sections.extend(s for s in updated_secs if s.tokens >= min_tokens)

    all_sections.sort(key=lambda s: (-s.tokens, s.file, s.start_line))
    final_files.sort(key=lambda f: (-f.total_tokens, f.file))

    return ProfileReport(
        root=str(root),
        total_files=len(final_files),
        total_tokens=grand_total,
        total_code_tokens=grand_code,
        files=tuple(final_files),
        top_sections=tuple(all_sections),
    )


def _bar(fraction: float, width: int = 16) -> str:
    filled = max(0, min(width, round(fraction * width)))
    return "█" * filled + "░" * (width - filled)


def render_profile_json(report: ProfileReport) -> str:
    """Serialize ``ProfileReport`` to formatted JSON."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_profile_terminal(report: ProfileReport, *, top_n: int = 15) -> str:
    """Render a section-level token flame-bar leaderboard for the terminal."""
    code_pct = (
        round((report.total_code_tokens / report.total_tokens) * 100.0, 1)
        if report.total_tokens
        else 0.0
    )
    lines = [
        f"context-doctor profile — {report.root}",
        (
            f"Files profiled: {report.total_files} | Total tokens: ~{report.total_tokens:,} | "
            f"Code blocks: ~{report.total_code_tokens:,} ({code_pct}%)"
        ),
    ]
    if not report.top_sections:
        lines.append("No Markdown instruction/rule sections found.")
        return "\n".join(lines)

    shown = report.top_sections[: max(1, top_n)]
    peak = shown[0].tokens or 1
    lines.append("")
    lines.append(f"Heaviest Sections (top {len(shown)} of {len(report.top_sections)}):")
    for rank, sec in enumerate(shown, start=1):
        bar = _bar(sec.tokens / peak)
        code_tag = f" [code {sec.code_pct:.0f}%]" if sec.code_pct >= 40.0 else ""
        loc = f"{sec.file}:L{sec.start_line}-L{sec.end_line}"
        heading = sec.heading if len(sec.heading) <= 46 else sec.heading[:43] + "..."
        lines.append(
            f"  {rank:>2}. {bar}  {sec.tokens:>6,} tok ({sec.share_of_total_pct:>4.1f}%)  "
            f"{heading}{code_tag}"
        )
        lines.append(f"      ↳ {loc} ({sec.lines} lines)")

    code_heavy = [s for s in shown if s.code_pct >= 40.0 and s.tokens >= 200]
    if code_heavy:
        lines.append("")
        lines.append(
            f"Tip: {len(code_heavy)} heavy section(s) are >=40% fenced code blocks — "
            "moving long examples into linked docs trims every startup turn."
        )
    return "\n".join(lines)


def render_profile_markdown(report: ProfileReport, *, top_n: int = 15) -> str:
    """Render a Markdown table summarizing the heaviest instruction sections."""
    lines = [
        "### context-doctor Section Profile",
        "",
        (
            f"- **Files profiled**: {report.total_files}\n"
            f"- **Total tokens**: ~{report.total_tokens:,}\n"
            f"- **Fenced code tokens**: ~{report.total_code_tokens:,}"
        ),
        "",
    ]
    if not report.top_sections:
        lines.append("_No Markdown instruction/rule sections found._")
        return "\n".join(lines)

    lines.append("| # | Section | Location | Tokens | Share | Code % |")
    lines.append("|---:|---|---|---:|---:|---:|")
    for rank, sec in enumerate(report.top_sections[: max(1, top_n)], start=1):
        safe_heading = sec.heading.replace("|", "\\|")
        loc = f"`{sec.file}:L{sec.start_line}-L{sec.end_line}`"
        lines.append(
            f"| {rank} | {safe_heading} | {loc} | {sec.tokens:,} | "
            f"{sec.share_of_total_pct:.1f}% | {sec.code_pct:.0f}% |"
        )
    return "\n".join(lines)
