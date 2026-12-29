"""Command-line interface for trace-diff."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .analyzer import analyze_steps, fmt_signed_tokens, fmt_tokens
from .app_launcher import launch_app
from .diff import diff_sessions
from .discovery import load_demo_texts
from .exporter import export_html_report
from .models import DiffReport, SessionReport
from .parsers import parse_trace_file, parse_trace_text

KIND_LABELS = {
    "zh": {
        "cache_bust": "缓存击穿",
        "thrashing": "工具空转",
        "context_spike": "上下文暴涨",
    },
    "en": {
        "cache_bust": "Cache Bust",
        "thrashing": "Thrashing",
        "context_spike": "Context Spike",
    },
}


def _configure_stdout_utf8() -> None:
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass


def _render_single_table(report: SessionReport, lang: str) -> str:
    s = report.summary
    kinds = KIND_LABELS[lang]
    lines: List[str] = []
    if lang == "zh":
        lines.append(f"trace-diff v{__version__} | 单次诊断 | {s.file_name} ({s.source_format})")
        lines.append("-" * 74)
        lines.append(
            f"步数: {s.steps:<6}  总 Token: {fmt_tokens(s.total_tokens):<8}  "
            f"缓存命中: {s.cache_pct:>5.1f}%  估算费用: ${s.estimated_cost_usd:.2f}"
        )
        lines.append(f"异常数: {s.anomaly_count}")
    else:
        lines.append(f"trace-diff v{__version__} | Single Session | {s.file_name} ({s.source_format})")
        lines.append("-" * 74)
        lines.append(
            f"Steps: {s.steps:<5}  Tokens: {fmt_tokens(s.total_tokens):<8}  "
            f"Cache: {s.cache_pct:>5.1f}%  Est. Cost: ${s.estimated_cost_usd:.2f}"
        )
        lines.append(f"Anomalies: {s.anomaly_count}")

    if report.anomalies:
        lines.append("-" * 74)
        hdr = (
            f"{'步骤':<12} {'异常类型':<12} {'特征':<18} {'损失':>10}  {'工具'}"
            if lang == "zh"
            else f"{'Step':<12} {'Signal':<14} {'Metric':<18} {'Impact':>10}  {'Tool'}"
        )
        lines.append(hdr)
        for a in report.anomalies:
            k_label = kinds.get(a.kind, a.kind)
            lines.append(
                f"{a.step_label:<12} {k_label:<12} {a.metric_summary:<18} "
                f"{('+' + fmt_tokens(a.wasted_tokens)):>10}  {a.tool}"
            )
    else:
        lines.append("未检测到异常。" if lang == "zh" else "No anomalies detected.")
    return "\n".join(lines)


def _render_diff_table(report: DiffReport, lang: str) -> str:
    sa = report.run_a.summary
    sb = report.run_b.summary
    d = report.delta
    kinds = KIND_LABELS[lang]
    lines: List[str] = []

    if lang == "zh":
        lines.append(f"trace-diff v{__version__} | 双会话对比 | {sa.file_name} -> {sb.file_name}")
        lines.append("-" * 78)
        lines.append(f"{'指标':<14} {'Run A':>14} {'Run B':>14} {'差值':>14}")
        lines.append(f"{'步数':<14} {sa.steps:>14} {sb.steps:>14} {d.steps:>+14}")
        lines.append(f"{'总 Token':<14} {fmt_tokens(sa.total_tokens):>14} {fmt_tokens(sb.total_tokens):>14} {fmt_signed_tokens(d.total_tokens):>14}")
        lines.append(f"{'缓存命中':<14} {sa.cache_pct:>13.1f}% {sb.cache_pct:>13.1f}% {d.cache_pct:>+13.1f}%")
        lines.append(f"{'估算费用':<14} {'$' + format(sa.estimated_cost_usd, '.2f'):>14} {'$' + format(sb.estimated_cost_usd, '.2f'):>14} {('+' if d.estimated_cost_usd >= 0 else '') + '$' + format(d.estimated_cost_usd, '.2f'):>14}")
        lines.append(f"{'异常数':<14} {sa.anomaly_count:>14} {sb.anomaly_count:>14} {d.anomaly_count:>+14}")
        lines.append("-" * 78)
        lines.append(f"首个分化点: {d.divergence_reason_zh}")
    else:
        lines.append(f"trace-diff v{__version__} | Run A vs Run B | {sa.file_name} -> {sb.file_name}")
        lines.append("-" * 78)
        lines.append(f"{'Metric':<14} {'Run A':>14} {'Run B':>14} {'Delta':>14}")
        lines.append(f"{'Steps':<14} {sa.steps:>14} {sb.steps:>14} {d.steps:>+14}")
        lines.append(f"{'Tokens':<14} {fmt_tokens(sa.total_tokens):>14} {fmt_tokens(sb.total_tokens):>14} {fmt_signed_tokens(d.total_tokens):>14}")
        lines.append(f"{'Cache Hit':<14} {sa.cache_pct:>13.1f}% {sb.cache_pct:>13.1f}% {d.cache_pct:>+13.1f}%")
        lines.append(f"{'Est. Cost':<14} {'$' + format(sa.estimated_cost_usd, '.2f'):>14} {'$' + format(sb.estimated_cost_usd, '.2f'):>14} {('+' if d.estimated_cost_usd >= 0 else '') + '$' + format(d.estimated_cost_usd, '.2f'):>14}")
        lines.append(f"{'Anomalies':<14} {sa.anomaly_count:>14} {sb.anomaly_count:>14} {d.anomaly_count:>+14}")
        lines.append("-" * 78)
        lines.append(f"First divergence: {d.divergence_reason_en}")

    if report.run_b.anomalies:
        lines.append("-" * 78)
        hdr = (
            f"{'步骤':<12} {'异常类型':<12} {'特征':<18} {'损失':>10}  {'工具'}"
            if lang == "zh"
            else f"{'Step':<12} {'Signal':<14} {'Metric':<18} {'Impact':>10}  {'Tool'}"
        )
        lines.append(hdr)
        for a in report.run_b.anomalies:
            k_label = kinds.get(a.kind, a.kind)
            lines.append(
                f"{a.step_label:<12} {k_label:<12} {a.metric_summary:<18} "
                f"{('+' + fmt_tokens(a.wasted_tokens)):>10}  {a.tool}"
            )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trace-diff",
        description="Diagnose KV cache busts, tool thrashing, and context spikes in Coding Agent traces.",
    )
    parser.add_argument("files", nargs="*", help="One trace file for diagnostics, or two files (Run A, Run B) for diff")
    parser.add_argument("--demo", action="store_true", help="Run built-in desensitized Run A vs Run B demo")
    parser.add_argument("--app", action="store_true", help="Launch standalone desktop application window")
    parser.add_argument("--port", type=int, default=0, help="Port for --app mode (default: auto)")
    parser.add_argument("--no-browser", action="store_true", help="Start local server in --app mode without opening a window")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit machine-readable JSON output")
    parser.add_argument("--lang", choices=("zh", "en"), default="zh", help="Output language (zh or en)")
    parser.add_argument("--export", metavar="FILE", help="Export self-contained offline HTML report")
    parser.add_argument("--version", action="version", version=f"trace-diff {__version__}")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdout_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.app:
        return launch_app(port=args.port, no_browser=args.no_browser, print_url=True)

    report: SessionReport | DiffReport
    if args.demo:
        text_a, text_b = load_demo_texts()
        sa, fa, wa = parse_trace_text(text_a, file_name="baseline_fix_auth.jsonl")
        sb, fb, wb = parse_trace_text(text_b, file_name="regression_fix_auth.jsonl")
        rep_a = analyze_steps(sa, file_name="baseline_fix_auth.jsonl", source_format=fa, label="Run A", warnings=wa)
        rep_b = analyze_steps(sb, file_name="regression_fix_auth.jsonl", source_format=fb, label="Run B", warnings=wb)
        report = diff_sessions(rep_a, rep_b)
    elif len(args.files) == 1:
        p = Path(args.files[0])
        if not p.exists():
            print(f"Error: file not found: {p}", file=sys.stderr)
            return 2
        steps, fmt, warns = parse_trace_file(p)
        report = analyze_steps(steps, file_name=p.name, source_format=fmt, label="Run", warnings=warns)
    elif len(args.files) == 2:
        pa, pb = Path(args.files[0]), Path(args.files[1])
        for p in (pa, pb):
            if not p.exists():
                print(f"Error: file not found: {p}", file=sys.stderr)
                return 2
        sa, fa, wa = parse_trace_file(pa)
        sb, fb, wb = parse_trace_file(pb)
        rep_a = analyze_steps(sa, file_name=pa.name, source_format=fa, label="Run A", warnings=wa)
        rep_b = analyze_steps(sb, file_name=pb.name, source_format=fb, label="Run B", warnings=wb)
        report = diff_sessions(rep_a, rep_b)
    else:
        parser.print_help()
        return 0

    if args.export:
        out_path = Path(args.export)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(export_html_report(report, lang=args.lang), encoding="utf-8")

    if args.as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    elif isinstance(report, DiffReport):
        print(_render_diff_table(report, lang=args.lang))
    else:
        print(_render_single_table(report, lang=args.lang))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
