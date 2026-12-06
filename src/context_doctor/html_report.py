# ruff: noqa: E501
"""Self-contained, offline interactive HTML dashboard renderer for context-doctor."""

from __future__ import annotations

import html
import json

from context_doctor import __version__
from context_doctor.models import ContextReport, Severity
from context_doctor.report import _estimate_100_turn_cost

_GRADE_COLORS: dict[str, str] = {
    "A": "#22c55e",
    "B": "#84cc16",
    "C": "#eab308",
    "D": "#f97316",
    "F": "#ef4444",
}


def _safe_json_for_script(obj: object) -> str:
    """Serialize JSON safely for embedding inside a ``<script>`` tag."""
    raw = json.dumps(obj, ensure_ascii=False)
    return raw.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render_html(
    report: ContextReport,
    *,
    price_per_m: float = 3.0,
) -> str:
    """Render a zero-dependency, single-file interactive HTML X-Ray dashboard."""
    grade_color = _GRADE_COLORS.get(report.grade, "#3b82f6")
    total = report.total_startup_tokens
    denom = max(1, total)
    inst_pct = round((report.instruction_tokens / denom) * 100.0, 1) if total else 0.0
    skill_pct = round((report.skill_startup_tokens / denom) * 100.0, 1) if total else 0.0
    mcp_pct = round((report.mcp_startup_tokens / denom) * 100.0, 1) if total else 0.0
    lazy_total = report.lazy_item_tokens + report.skill_lazy_tokens
    uncached_cost, cached_cost = _estimate_100_turn_cost(total, price_per_m)

    err_count = sum(1 for d in report.diagnostics if d.severity is Severity.ERROR)
    warn_count = sum(1 for d in report.diagnostics if d.severity is Severity.WARNING)
    info_count = sum(1 for d in report.diagnostics if d.severity is Severity.INFO)

    # SVG radial ring gauge math (radius=44, circumference ≈ 276.46)
    circ = 276.46
    dash_offset = round(circ * (1.0 - max(0, min(100, report.health_score)) / 100.0), 2)

    scope_label = "project + global" if report.include_global else "project only"
    safe_root = html.escape(report.root, quote=True)
    safe_tok = html.escape(report.tokenizer, quote=True)
    safe_ver = html.escape(__version__, quote=True)

    payload = {
        "diagnostics": [d.to_dict() for d in report.diagnostics],
        "always_items": [
            {
                "path": i.path,
                "harness": i.harness,
                "scope": i.scope,
                "tokens": i.tokens,
                "lines": i.lines,
            }
            for i in report.items
            if i.always_loaded
        ],
        "nested_items": [
            {
                "path": i.path,
                "harness": i.harness,
                "tokens": i.tokens,
                "lines": i.lines,
            }
            for i in report.items
            if i.category == "nested-instructions"
        ],
        "mcp_servers": [
            {
                "name": m.name,
                "harness": m.harness,
                "transport": m.transport,
                "command_hint": m.command_hint,
                "disabled": m.disabled,
                "estimated_tools": m.estimated_tools,
                "estimated_tokens": m.estimated_tokens,
                "token_source": m.token_source,
                "top_tools": list(m.top_tools),
                "probe_error": m.probe_error,
            }
            for m in report.mcp_servers
            if not m.disabled
        ],
        "skills": [
            {
                "name": s.name,
                "path": s.path,
                "harness": s.harness,
                "scope": s.scope,
                "description_tokens": s.description_tokens,
                "body_tokens": s.body_tokens,
            }
            for s in report.skills
        ],
    }
    embedded_json = _safe_json_for_script(payload)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>context-doctor X-Ray — Grade {html.escape(report.grade)}</title>
<style>
  :root {{
    --bg: #0b1020;
    --panel: #131a2e;
    --panel-2: #1a2340;
    --border: #263255;
    --text: #e6ecf8;
    --muted: #93a3c7;
    --accent: #60a5fa;
    --inst: #60a5fa;
    --skill: #c084fc;
    --mcp: #f59e0b;
    --err: #ef4444;
    --warn: #f59e0b;
    --info: #38bdf8;
    --ok: #22c55e;
  }}
  [data-theme="light"] {{
    --bg: #f6f8fc;
    --panel: #ffffff;
    --panel-2: #eef2fa;
    --border: #d8e1f0;
    --text: #111827;
    --muted: #4b5563;
    --accent: #2563eb;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 28px 20px 64px; }}
  header {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 24px;
  }}
  .brand {{ font-size: 20px; font-weight: 700; letter-spacing: -0.02em; }}
  .brand span {{ color: var(--accent); }}
  .meta {{ font-size: 13px; color: var(--muted); word-break: break-all; }}
  .btn {{
    background: var(--panel); color: var(--text); border: 1px solid var(--border);
    padding: 7px 12px; border-radius: 8px; cursor: pointer; font-size: 13px;
  }}
  .btn:hover {{ border-color: var(--accent); }}
  .grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 16px; margin-bottom: 20px;
  }}
  .card {{
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 14px; padding: 18px 20px;
  }}
  .card h2 {{
    margin: 0 0 12px; font-size: 14px; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--muted);
  }}
  .hero {{ display: flex; align-items: center; gap: 18px; }}
  .gauge {{ position: relative; width: 104px; height: 104px; flex-shrink: 0; }}
  .gauge svg {{ transform: rotate(-90deg); width: 104px; height: 104px; }}
  .gauge-val {{
    position: absolute; inset: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; font-weight: 800;
  }}
  .gauge-grade {{ font-size: 28px; line-height: 1; color: {grade_color}; }}
  .gauge-score {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .kpi {{ font-size: 26px; font-weight: 700; letter-spacing: -0.02em; }}
  .sub {{ font-size: 13px; color: var(--muted); margin-top: 4px; }}
  .bar-track {{
    width: 100%; height: 12px; background: var(--panel-2); border-radius: 999px;
    overflow: hidden; display: flex; margin: 12px 0 10px;
  }}
  .bar-seg {{ height: 100%; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; color: var(--muted); }}
  .dot {{
    display: inline-block; width: 10px; height: 10px; border-radius: 3px;
    margin-right: 6px; vertical-align: middle;
  }}
  .toolbar {{
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
    justify-content: space-between; margin-bottom: 12px;
  }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .pill {{
    background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
    padding: 5px 11px; border-radius: 999px; font-size: 12px; cursor: pointer;
  }}
  .pill.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
  input.search {{
    background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 10px; font-size: 13px; min-width: 220px;
  }}
  .diag {{
    border: 1px solid var(--border); border-left-width: 4px; border-radius: 10px;
    padding: 12px 14px; margin-bottom: 10px; background: var(--panel-2);
  }}
  .diag.error {{ border-left-color: var(--err); }}
  .diag.warning {{ border-left-color: var(--warn); }}
  .diag.info {{ border-left-color: var(--info); }}
  .diag-head {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-weight: 600; }}
  .tag {{
    font-size: 11px; padding: 2px 7px; border-radius: 6px; font-weight: 700;
    text-transform: uppercase;
  }}
  .tag.error {{ background: rgba(239,68,68,.18); color: var(--err); }}
  .tag.warning {{ background: rgba(245,158,11,.18); color: var(--warn); }}
  .tag.info {{ background: rgba(56,189,248,.18); color: var(--info); }}
  .tag.save {{ background: rgba(34,197,94,.16); color: var(--ok); }}
  .diag-msg {{ font-size: 13px; margin: 6px 0 4px; }}
  .diag-fix {{ font-size: 12px; color: var(--muted); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; cursor: pointer; user-select: none; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px;
    background: var(--panel-2); padding: 2px 5px; border-radius: 5px;
  }}
  .empty {{ color: var(--muted); font-size: 13px; padding: 12px 0; }}
  footer {{ margin-top: 28px; text-align: center; font-size: 12px; color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="brand"><span>context-doctor</span> X-Ray Dashboard</div>
      <div class="meta">Root: {safe_root} &middot; Scope: {scope_label} &middot; Tokenizer: {safe_tok}</div>
    </div>
    <button class="btn" id="themeBtn" type="button">Toggle Light / Dark</button>
  </header>

  <section class="grid">
    <div class="card hero">
      <div class="gauge">
        <svg viewBox="0 0 104 104" aria-hidden="true">
          <circle cx="52" cy="52" r="44" fill="none" stroke="var(--panel-2)" stroke-width="10" />
          <circle cx="52" cy="52" r="44" fill="none" stroke="{grade_color}" stroke-width="10"
            stroke-linecap="round" stroke-dasharray="{circ}" stroke-dashoffset="{dash_offset}" />
        </svg>
        <div class="gauge-val">
          <div class="gauge-grade">{html.escape(report.grade)}</div>
          <div class="gauge-score">{report.health_score}/100</div>
        </div>
      </div>
      <div>
        <h2>Health Score</h2>
        <div class="kpi">{err_count} err &middot; {warn_count} warn</div>
        <div class="sub">{info_count} info finding(s)</div>
      </div>
    </div>

    <div class="card">
      <h2>Startup Context Tax</h2>
      <div class="kpi">~{total:,} tok</div>
      <div class="sub">{report.window_utilization_pct:.2f}% of {report.window_tokens:,}-token window</div>
      <div class="sub">On-demand / lazy context: ~{lazy_total:,} tok</div>
    </div>

    <div class="card">
      <h2>Est. 100-Turn Overhead</h2>
      <div class="kpi">${cached_cost:.2f} <span style="font-size:14px;color:var(--muted)">cached</span></div>
      <div class="sub">${uncached_cost:.2f} uncached (@ ${price_per_m:.2f}/1M input tokens)</div>
    </div>
  </section>

  <section class="card" style="margin-bottom:20px;">
    <h2>Startup Token Breakdown</h2>
    <div class="bar-track" role="img" aria-label="Startup token composition">
      <div class="bar-seg" style="width:{inst_pct}%;background:var(--inst)"></div>
      <div class="bar-seg" style="width:{skill_pct}%;background:var(--skill)"></div>
      <div class="bar-seg" style="width:{mcp_pct}%;background:var(--mcp)"></div>
    </div>
    <div class="legend">
      <span><i class="dot" style="background:var(--inst)"></i>Instructions: <strong>{report.instruction_tokens:,}</strong> ({inst_pct}%)</span>
      <span><i class="dot" style="background:var(--skill)"></i>Skill Metadata: <strong>{report.skill_startup_tokens:,}</strong> ({skill_pct}%)</span>
      <span><i class="dot" style="background:var(--mcp)"></i>Active MCP Schemas: <strong>{report.mcp_startup_tokens:,}</strong> ({mcp_pct}%)</span>
    </div>
  </section>

  <section class="card" style="margin-bottom:20px;">
    <h2>Diagnostics</h2>
    <div class="toolbar">
      <div class="pills" id="diagFilters">
        <button class="pill active" data-sev="all" type="button">All ({len(report.diagnostics)})</button>
        <button class="pill" data-sev="error" type="button">Errors ({err_count})</button>
        <button class="pill" data-sev="warning" type="button">Warnings ({warn_count})</button>
        <button class="pill" data-sev="info" type="button">Info ({info_count})</button>
      </div>
      <input class="search" id="diagSearch" type="search" placeholder="Filter diagnostics (e.g. CD010)..." />
    </div>
    <div id="diagList"></div>
  </section>

  <section class="card">
    <h2>Context Inventory</h2>
    <div class="toolbar">
      <div class="pills" id="invTabs">
        <button class="pill active" data-tab="always" type="button">Always-Loaded ({len(payload["always_items"])})</button>
        <button class="pill" data-tab="mcp" type="button">Active MCP ({len(payload["mcp_servers"])})</button>
        <button class="pill" data-tab="skills" type="button">Skills ({len(payload["skills"])})</button>
        <button class="pill" data-tab="nested" type="button">Nested Monorepo ({len(payload["nested_items"])})</button>
      </div>
      <input class="search" id="invSearch" type="search" placeholder="Search path, server, or skill..." />
    </div>
    <div id="invTable"></div>
  </section>

  <footer>Generated offline by context-doctor v{safe_ver} &middot; Zero telemetry &middot; Zero external assets</footer>
</div>
<script>
const DATA = {embedded_json};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
const fmt = (n) => Number(n || 0).toLocaleString("en-US");

let activeSev = "all";
let diagQuery = "";
let activeTab = "always";
let invQuery = "";

function renderDiagnostics() {{
  const el = document.getElementById("diagList");
  const rows = DATA.diagnostics.filter((d) => {{
    if (activeSev !== "all" && d.severity !== activeSev) return false;
    if (diagQuery) {{
      const hay = `${{d.code}} ${{d.title}} ${{d.message}} ${{d.path || ""}}`.toLowerCase();
      if (!hay.includes(diagQuery)) return false;
    }}
    return true;
  }});
  if (!rows.length) {{
    el.innerHTML = '<div class="empty">No matching diagnostics. Startup context looks clean.</div>';
    return;
  }}
  el.innerHTML = rows.map((d) => `
    <div class="diag ${{esc(d.severity)}}">
      <div class="diag-head">
        <span class="tag ${{esc(d.severity)}}">${{esc(d.severity)}}</span>
        <code>${{esc(d.code)}}</code>
        <span>${{esc(d.title)}}</span>
        ${{d.estimated_savings ? `<span class="tag save">save ~${{fmt(d.estimated_savings)}} tok</span>` : ""}}
      </div>
      <div class="diag-msg">${{esc(d.message)}}</div>
      <div class="diag-fix">Fix: ${{esc(d.suggestion)}}</div>
    </div>
  `).join("");
}}

function renderInventory() {{
  const el = document.getElementById("invTable");
  const q = invQuery;
  if (activeTab === "always") {{
    const rows = DATA.always_items.filter((i) => !q || `${{i.path}} ${{i.harness}} ${{i.scope}}`.toLowerCase().includes(q));
    if (!rows.length) {{ el.innerHTML = '<div class="empty">No always-loaded instruction files.</div>'; return; }}
    el.innerHTML = `<table><thead><tr><th>File</th><th>Harness</th><th>Scope</th><th class="num">Lines</th><th class="num">Tokens</th></tr></thead><tbody>` +
      rows.map((i) => `<tr><td><code>${{esc(i.path)}}</code></td><td>${{esc(i.harness)}}</td><td>${{esc(i.scope)}}</td><td class="num">${{fmt(i.lines)}}</td><td class="num"><strong>${{fmt(i.tokens)}}</strong></td></tr>`).join("") +
      `</tbody></table>`;
  }} else if (activeTab === "mcp") {{
    const rows = DATA.mcp_servers.filter((m) => !q || `${{m.name}} ${{m.harness}} ${{m.command_hint}}`.toLowerCase().includes(q));
    if (!rows.length) {{ el.innerHTML = '<div class="empty">No active MCP servers.</div>'; return; }}
    el.innerHTML = `<table><thead><tr><th>Server</th><th>Harness</th><th>Transport</th><th>Source</th><th class="num">Tools</th><th class="num">Tokens</th></tr></thead><tbody>` +
      rows.map((m) => `<tr><td><code>${{esc(m.name)}}</code><div class="sub">${{esc(m.command_hint)}}</div></td><td>${{esc(m.harness)}}</td><td>${{esc(m.transport)}}</td><td>${{esc(m.token_source)}}</td><td class="num">${{fmt(m.estimated_tools)}}</td><td class="num"><strong>${{fmt(m.estimated_tokens)}}</strong></td></tr>`).join("") +
      `</tbody></table>`;
  }} else if (activeTab === "skills") {{
    const rows = DATA.skills.filter((s) => !q || `${{s.name}} ${{s.path}} ${{s.harness}}`.toLowerCase().includes(q));
    if (!rows.length) {{ el.innerHTML = '<div class="empty">No skills discovered.</div>'; return; }}
    el.innerHTML = `<table><thead><tr><th>Skill</th><th>Harness</th><th>Scope</th><th class="num">Desc (Startup)</th><th class="num">Body (Lazy)</th></tr></thead><tbody>` +
      rows.map((s) => `<tr><td><code>${{esc(s.name)}}</code><div class="sub">${{esc(s.path)}}</div></td><td>${{esc(s.harness)}}</td><td>${{esc(s.scope)}}</td><td class="num"><strong>${{fmt(s.description_tokens)}}</strong></td><td class="num">${{fmt(s.body_tokens)}}</td></tr>`).join("") +
      `</tbody></table>`;
  }} else {{
    const rows = DATA.nested_items.filter((i) => !q || `${{i.path}} ${{i.harness}}`.toLowerCase().includes(q));
    if (!rows.length) {{ el.innerHTML = '<div class="empty">No nested monorepo instructions discovered.</div>'; return; }}
    el.innerHTML = `<table><thead><tr><th>File</th><th>Harness</th><th class="num">Lines</th><th class="num">Tokens (On-Demand)</th></tr></thead><tbody>` +
      rows.map((i) => `<tr><td><code>${{esc(i.path)}}</code></td><td>${{esc(i.harness)}}</td><td class="num">${{fmt(i.lines)}}</td><td class="num"><strong>${{fmt(i.tokens)}}</strong></td></tr>`).join("") +
      `</tbody></table>`;
  }}
}}

document.getElementById("diagFilters").addEventListener("click", (e) => {{
  const btn = e.target.closest("button[data-sev]");
  if (!btn) return;
  activeSev = btn.dataset.sev;
  document.querySelectorAll("#diagFilters .pill").forEach((b) => b.classList.toggle("active", b === btn));
  renderDiagnostics();
}});
document.getElementById("diagSearch").addEventListener("input", (e) => {{
  diagQuery = e.target.value.trim().toLowerCase();
  renderDiagnostics();
}});
document.getElementById("invTabs").addEventListener("click", (e) => {{
  const btn = e.target.closest("button[data-tab]");
  if (!btn) return;
  activeTab = btn.dataset.tab;
  document.querySelectorAll("#invTabs .pill").forEach((b) => b.classList.toggle("active", b === btn));
  renderInventory();
}});
document.getElementById("invSearch").addEventListener("input", (e) => {{
  invQuery = e.target.value.trim().toLowerCase();
  renderInventory();
}});
document.getElementById("themeBtn").addEventListener("click", () => {{
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
}});

renderDiagnostics();
renderInventory();
</script>
</body>
</html>
"""
