"""Shields.io JSON and standalone SVG health badge generators (zero dependencies)."""

from __future__ import annotations

import json
from xml.sax.saxutils import escape

from context_doctor.models import ContextReport

_GRADE_COLORS: dict[str, tuple[str, str]] = {
    "A": ("brightgreen", "#4c1"),
    "B": ("green", "#97ca00"),
    "C": ("yellow", "#dfb317"),
    "D": ("orange", "#fe7d37"),
    "F": ("red", "#e05d44"),
}


def format_compact_tokens(tokens: int) -> str:
    """Format a token count compactly for badges (e.g. 850 tok, 2.4k tok)."""
    if tokens >= 1_000_000:
        return f"{tokens / 1_000_000:.1f}M tok"
    if tokens >= 1_000:
        return f"{tokens / 1_000:.1f}k tok"
    return f"{tokens} tok"


def grade_color(grade: str) -> tuple[str, str]:
    """Return ``(shields_color_name, hex_color)`` for a health grade A-F."""
    return _GRADE_COLORS.get(grade.upper(), ("lightgrey", "#9f9f9f"))


def _badge_message(report: ContextReport) -> str:
    return f"Grade {report.grade} · {format_compact_tokens(report.total_startup_tokens)}"


def render_badge_json(report: ContextReport, *, label: str = "context-doctor") -> str:
    """Render a shields.io Endpoint Badge JSON payload."""
    color_name, _ = grade_color(report.grade)
    payload = {
        "schemaVersion": 1,
        "label": label,
        "message": _badge_message(report),
        "color": color_name,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_badge_svg(report: ContextReport, *, label: str = "context-doctor") -> str:
    """Render a self-contained flat SVG badge for READMEs or CI artifacts."""
    _, hex_color = grade_color(report.grade)
    message = _badge_message(report)
    safe_label = escape(label)
    safe_message = escape(message)

    # Approximate Verdana 11px character widths for clean flat badge sizing
    left_w = max(54, int(len(label) * 6.8 + 16))
    right_w = max(72, int(len(message) * 6.6 + 16))
    total_w = left_w + right_w
    left_x = left_w * 5
    right_x = (left_w + right_w / 2) * 10

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20" '
        f'role="img" aria-label="{safe_label}: {safe_message}">\n'
        f"  <title>{safe_label}: {safe_message}</title>\n"
        f'  <linearGradient id="s" x2="0" y2="100%">\n'
        f'    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>\n'
        f'    <stop offset="1" stop-opacity=".1"/>\n'
        f"  </linearGradient>\n"
        f'  <clipPath id="r"><rect width="{total_w}" height="20" rx="3" fill="#fff"/></clipPath>\n'
        f'  <g clip-path="url(#r)">\n'
        f'    <rect width="{left_w}" height="20" fill="#555"/>\n'
        f'    <rect x="{left_w}" width="{right_w}" height="20" fill="{hex_color}"/>\n'
        f'    <rect width="{total_w}" height="20" fill="url(#s)"/>\n'
        f"  </g>\n"
        f'  <g fill="#fff" text-anchor="middle" '
        f'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        f'text-rendering="geometricPrecision" font-size="110">\n'
        f'    <text aria-hidden="true" x="{left_x}" y="150" fill="#010101" '
        f'fill-opacity=".3">{safe_label}</text>\n'
        f'    <text x="{left_x}" y="140" fill="#fff">{safe_label}</text>\n'
        f'    <text aria-hidden="true" x="{right_x:.0f}" y="150" fill="#010101" '
        f'fill-opacity=".3">{safe_message}</text>\n'
        f'    <text x="{right_x:.0f}" y="140" fill="#fff">{safe_message}</text>\n'
        f"  </g>\n"
        f"</svg>"
    )
