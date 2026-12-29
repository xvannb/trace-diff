"""Side-by-side Run A vs Run B diff engine."""

from __future__ import annotations

from typing import Optional, Tuple

from .analyzer import fmt_signed_tokens
from .models import DiffDelta, DiffReport, SessionReport


def _find_divergence(run_a: SessionReport, run_b: SessionReport) -> Tuple[Optional[int], str, str]:
    steps_a = run_a.steps
    steps_b = run_b.steps
    shared = min(len(steps_a), len(steps_b))

    for i in range(shared):
        sa = steps_a[i]
        sb = steps_b[i]
        cache_diff = sb.cache_pct - sa.cache_pct
        if cache_diff <= -25.0 and sb.input_new >= 5_000:
            return (
                sb.step,
                f"Step {sb.step}: cache hit diverged ({sa.cache_pct:.0f}% vs {sb.cache_pct:.0f}%).",
                f"第 {sb.step} 步缓存命中率分化（{sa.cache_pct:.0f}% vs {sb.cache_pct:.0f}%）。",
            )
        if sa.tool != sb.tool or sa.target != sb.target:
            return (
                sb.step,
                f"Step {sb.step}: tool path diverged ({sa.tool} vs {sb.tool}).",
                f"第 {sb.step} 步工具调用分化（{sa.tool} vs {sb.tool}）。",
            )
        if sa.total > 0 and abs(sb.total - sa.total) / sa.total >= 0.40 and abs(sb.total - sa.total) >= 20_000:
            return (
                sb.step,
                f"Step {sb.step}: token volume diverged ({fmt_signed_tokens(sb.total - sa.total)}).",
                f"第 {sb.step} 步单步 Token 显著分化（{fmt_signed_tokens(sb.total - sa.total)}）。",
            )

    if len(steps_b) > len(steps_a):
        step_num = len(steps_a) + 1
        return (
            step_num,
            f"Step {step_num}: Run B continued beyond Run A ({len(steps_b) - len(steps_a)} extra steps).",
            f"第 {step_num} 步起 Run B 超出基线（多出 {len(steps_b) - len(steps_a)} 步）。",
        )
    if len(steps_a) > len(steps_b):
        step_num = len(steps_b) + 1
        return (
            step_num,
            f"Step {step_num}: Run B ended earlier than Run A.",
            f"第 {step_num} 步起 Run B 提前结束。",
        )

    return (
        None,
        "No significant step divergence detected.",
        "未检测到显著步骤分化。",
    )


def diff_sessions(run_a: SessionReport, run_b: SessionReport) -> DiffReport:
    """Compare baseline Run A against target Run B."""
    sa = run_a.summary
    sb = run_b.summary
    div_step, reason_en, reason_zh = _find_divergence(run_a, run_b)

    delta = DiffDelta(
        steps=sb.steps - sa.steps,
        total_tokens=sb.total_tokens - sa.total_tokens,
        cache_pct=round(sb.cache_pct - sa.cache_pct, 1),
        duration_sec=round(sb.duration_sec - sa.duration_sec, 1),
        estimated_cost_usd=round(sb.estimated_cost_usd - sa.estimated_cost_usd, 4),
        anomaly_count=sb.anomaly_count - sa.anomaly_count,
        divergence_step=div_step,
        divergence_reason_en=reason_en,
        divergence_reason_zh=reason_zh,
    )
    return DiffReport(run_a=run_a, run_b=run_b, delta=delta)
