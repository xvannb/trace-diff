"""Self-contained offline HTML report exporter for trace-diff."""

from __future__ import annotations

import html
from typing import Any, Dict, List

from .analyzer import fmt_signed_tokens, fmt_tokens
from .models import DiffReport, SessionReport

LABELS = {
    "zh": {
        "title": "trace-diff 诊断报告",
        "tokens": "Tokens",
        "cache": "缓存",
        "anomalies": "异常",
        "delta": "差值",
        "steps": "步数",
        "cost": "估算费用",
        "track_title": "步进消耗与缓存轨",
        "anom_title": "异常锚点",
        "step_col": "步骤",
        "signal_col": "异常类型",
        "tool_col": "工具调用",
        "metric_col": "特征变化",
        "impact_col": "损失量",
        "no_anom": "未检测到异常",
        "kinds": {
            "cache_bust": "缓存击穿",
            "thrashing": "工具空转",
            "context_spike": "上下文暴涨",
        },
    },
    "en": {
        "title": "trace-diff Diagnostic Report",
        "tokens": "Tokens",
        "cache": "Cache",
        "anomalies": "Anomalies",
        "delta": "Delta",
        "steps": "Steps",
        "cost": "Est. Cost",
        "track_title": "Step Telemetry & Cache Track",
        "anom_title": "Anomaly Anchors",
        "step_col": "Step",
        "signal_col": "Signal",
        "tool_col": "Tool Call",
        "metric_col": "Metric",
        "impact_col": "Impact",
        "no_anom": "No anomalies detected",
        "kinds": {
            "cache_bust": "Cache Bust",
            "thrashing": "Thrashing",
            "context_spike": "Context Spike",
        },
    },
}


def _svg_tracks(steps: List[Dict[str, Any]], ref_steps: List[Dict[str, Any]] | None) -> str:
    if not steps:
        return ""
    max_tok = max((s["total"] for s in steps), default=1) or 1
    if ref_steps:
        max_tok = max(max_tok, max((s["total"] for s in ref_steps), default=1))
    width = 960
    h_tok = 140
    h_cache = 56
    gap = 18
    total_h = h_tok + gap + h_cache + 22
    n = len(steps)
    col_w = width / max(1, n)
    bar_w = max(2.0, col_w * 0.72)
    pad = (col_w - bar_w) / 2.0

    parts = [
        f'<svg viewBox="0 0 {width} {total_h}" width="100%" height="auto" role="img" aria-label="Step telemetry">'
    ]
    for i, s in enumerate(steps):
        x = i * col_w + pad
        is_fault = bool(s.get("anomaly"))
        if is_fault:
            parts.append(
                f'<rect x="{i * col_w:.1f}" y="0" width="{col_w:.1f}" height="{h_tok + gap + h_cache}" fill="#fdf1ef"/>'
            )
            parts.append(
                f'<rect x="{i * col_w:.1f}" y="0" width="{col_w:.1f}" height="3" fill="#c93b2b"/>'
            )
        bar_h = max(2.0, (s["total"] / max_tok) * (h_tok - 8))
        y_top = h_tok - bar_h
        # Stacked segments: cache_read (bottom), cache_write, input_new, output (top)
        tot = max(1, s["total"])
        h_cr = bar_h * (s["cache_read"] / tot)
        h_cw = bar_h * (s["cache_write"] / tot)
        h_in = bar_h * (s["input_new"] / tot)
        h_out = max(0.0, bar_h - h_cr - h_cw - h_in)

        cur_y = h_tok
        for seg_h, color in (
            (h_cr, "#99aec4"),
            (h_cw, "#c68b3e"),
            (h_in, "#c93b2b"),
            (h_out, "#3e4652"),
        ):
            if seg_h > 0.3:
                cur_y -= seg_h
                parts.append(
                    f'<rect x="{x:.1f}" y="{cur_y:.1f}" width="{bar_w:.1f}" height="{seg_h:.1f}" fill="{color}"/>'
                )

        if ref_steps and i < len(ref_steps):
            ref_h = (ref_steps[i]["total"] / max_tok) * (h_tok - 8)
            ry = h_tok - ref_h
            parts.append(
                f'<line x1="{x - 1:.1f}" y1="{ry:.1f}" x2="{x + bar_w + 1:.1f}" y2="{ry:.1f}" stroke="#2f3742" stroke-width="2"/>'
            )

        # Cache hit bar
        c_h = max(1.5, (s["cache_pct"] / 100.0) * (h_cache - 4))
        c_y = h_tok + gap + (h_cache - c_h)
        c_fill = "#c93b2b" if s["cache_pct"] < 50.0 else "#2a62b7"
        parts.append(
            f'<rect x="{x:.1f}" y="{c_y:.1f}" width="{bar_w:.1f}" height="{c_h:.1f}" fill="{c_fill}"/>'
        )

        step_num = s["step"]
        if step_num == 1 or step_num == n or step_num % 5 == 0 or is_fault:
            tx = i * col_w + col_w / 2.0
            t_fill = "#c93b2b" if is_fault else "#636c77"
            parts.append(
                f'<text x="{tx:.1f}" y="{total_h - 4}" text-anchor="middle" font-size="11" font-family="ui-monospace,Consolas,monospace" fill="{t_fill}">{step_num}</text>'
            )

    parts.append(f'<line x1="0" y1="{h_tok}" x2="{width}" y2="{h_tok}" stroke="#d5dce3" stroke-width="1"/>')
    parts.append("</svg>")
    return "\n".join(parts)


def export_html_report(report: SessionReport | DiffReport, lang: str = "zh") -> str:
    """Render a self-contained single-file HTML diagnostic card."""
    loc = LABELS["en" if lang == "en" else "zh"]
    is_diff = isinstance(report, DiffReport)

    if is_diff:
        primary = report.run_b.to_dict()
        ref = report.run_a.to_dict()
        delta = report.delta.to_dict()
        subtitle = f"{ref['summary']['file_name']} -> {primary['summary']['file_name']}"
        kpi4_label = loc["delta"]
        kpi4_val = fmt_signed_tokens(delta["total_tokens"])
        kpi4_sub = f"{delta['cache_pct']:+.1f}% {loc['cache']}"
        delta_tok_str = fmt_signed_tokens(delta["total_tokens"])
        delta_cache_str = f"{delta['cache_pct']:+.1f}%"
    else:
        primary = report.to_dict()
        ref = None
        subtitle = primary["summary"]["file_name"]
        kpi4_label = loc["cost"]
        kpi4_val = f"${primary['summary']['estimated_cost_usd']:.2f}"
        kpi4_sub = f"{primary['summary']['steps']} {loc['steps']}"
        delta_tok_str = f"{primary['summary']['steps']} {loc['steps']}"
        delta_cache_str = primary["summary"]["source_format"]

    s = primary["summary"]
    svg = _svg_tracks(primary["steps"], ref["steps"] if ref else None)

    rows: List[str] = []
    for a in primary["anomalies"]:
        kind_label = loc["kinds"].get(a["kind"], a["kind"])
        rows.append(
            "<tr>"
            f"<td class='mono bold'>{html.escape(a['step_label'])}</td>"
            f"<td><span class='tag'>{html.escape(kind_label)}</span></td>"
            f"<td class='mono'>{html.escape(a['tool'])}</td>"
            f"<td class='mono num'>{html.escape(a['metric_summary'])}</td>"
            f"<td class='mono num fault'>+{html.escape(fmt_tokens(a['wasted_tokens']))}</td>"
            "</tr>"
        )

    anom_body = "\n".join(rows) if rows else f"<tr><td colspan='5' class='muted'>{html.escape(loc['no_anom'])}</td></tr>"

    return f"""<!doctype html>
<html lang="{'en' if lang == 'en' else 'zh-CN'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(loc['title'])}</title>
<style>
:root{{--bg:#f8f9fb;--bg2:#f1f3f6;--ink:#1b2028;--muted:#5b6470;--rule:#d8dfe7;--accent:#2a62b7;--fault:#c93b2b;--fault-bg:#fdf1ef;}}
*{{box-sizing:border-box}}
body{{margin:0;padding:24px;background:var(--bg);color:var(--ink);font:14px/1.5 "Segoe UI","PingFang SC",system-ui,sans-serif}}
.wrap{{max-width:1040px;margin:0 auto;border:1px solid var(--rule);background:#fff}}
header{{display:flex;justify-content:space-between;align-items:baseline;padding:14px 20px;border-bottom:1px solid var(--rule)}}
h1{{margin:0;font-size:16px;letter-spacing:-.02em}}
.sub{{font-size:12px;color:var(--muted);font-family:ui-monospace,Consolas,monospace}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);border-bottom:1px solid var(--rule)}}
.kpi{{padding:12px 20px;border-right:1px solid var(--rule)}}
.kpi:last-child{{border-right:0}}
.kpi-l{{font-size:12px;color:var(--muted)}}
.kpi-v{{font:600 20px/1.2 ui-monospace,Consolas,monospace;font-variant-numeric:tabular-nums}}
.kpi-d{{font:500 12px/1.2 ui-monospace,Consolas,monospace;color:var(--muted);margin-left:6px}}
.fault{{color:var(--fault)}}
section{{padding:16px 20px;border-bottom:1px solid var(--rule)}}
section:last-child{{border-bottom:0}}
h2{{margin:0 0 10px;font-size:13px;font-weight:600}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--rule);text-align:left}}
th{{background:var(--bg2);color:var(--muted);font-weight:500}}
.num{{text-align:right}}
.mono{{font-family:ui-monospace,Consolas,monospace;font-variant-numeric:tabular-nums}}
.bold{{font-weight:600}}
.muted{{color:var(--muted)}}
.tag{{display:inline-block;padding:2px 6px;border-radius:2px;background:var(--fault-bg);color:var(--fault);font-size:12px;font-weight:600}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>trace-diff</h1>
    <span class="sub">{html.escape(subtitle)}</span>
  </header>
  <div class="kpis">
    <div class="kpi"><div class="kpi-l">{html.escape(loc['tokens'])}</div><span class="kpi-v">{html.escape(fmt_tokens(s['total_tokens']))}</span><span class="kpi-d {'fault' if is_diff and report.delta.total_tokens > 0 else ''}">{html.escape(delta_tok_str)}</span></div>
    <div class="kpi"><div class="kpi-l">{html.escape(loc['cache'])}</div><span class="kpi-v">{s['cache_pct']:.1f}%</span><span class="kpi-d {'fault' if is_diff and report.delta.cache_pct < 0 else ''}">{html.escape(delta_cache_str)}</span></div>
    <div class="kpi"><div class="kpi-l">{html.escape(loc['anomalies'])}</div><span class="kpi-v">{s['anomaly_count']}</span></div>
    <div class="kpi"><div class="kpi-l">{html.escape(kpi4_label)}</div><span class="kpi-v {'fault' if is_diff and report.delta.total_tokens > 0 else ''}">{html.escape(kpi4_val)}</span><span class="kpi-d">{html.escape(kpi4_sub)}</span></div>
  </div>
  <section>
    <h2>{html.escape(loc['track_title'])}</h2>
    {svg}
  </section>
  <section>
    <h2>{html.escape(loc['anom_title'])}</h2>
    <table>
      <thead><tr><th>{html.escape(loc['step_col'])}</th><th>{html.escape(loc['signal_col'])}</th><th>{html.escape(loc['tool_col'])}</th><th class="num">{html.escape(loc['metric_col'])}</th><th class="num">{html.escape(loc['impact_col'])}</th></tr></thead>
      <tbody>{anom_body}</tbody>
    </table>
  </section>
</div>
</body>
</html>
"""
