"""Diagnostic analyzer for Coding Agent session traces.

Detects three high-signal failure modes:
1. cache_bust    -- KV cache hit rate cliff / prefix invalidation
2. thrashing     -- Repeated tool+target retries or error loops
3. context_spike -- Sudden single-step context inflation & carry-forward tax
"""

from __future__ import annotations

import statistics
from typing import Dict, List, Optional, Tuple

from .models import Anomaly, SessionReport, SessionSummary, StepRecord

# Public reference pricing (USD per 1M tokens, mid-tier coding model baseline)
PRICE_INPUT_NEW_PER_M = 3.00
PRICE_CACHE_READ_PER_M = 0.30
PRICE_CACHE_WRITE_PER_M = 3.75
PRICE_OUTPUT_PER_M = 15.00


def estimate_cost_usd(
    cache_read: int,
    input_new: int,
    cache_write: int,
    output: int,
) -> float:
    cost = (
        (cache_read / 1_000_000.0) * PRICE_CACHE_READ_PER_M
        + (input_new / 1_000_000.0) * PRICE_INPUT_NEW_PER_M
        + (cache_write / 1_000_000.0) * PRICE_CACHE_WRITE_PER_M
        + (output / 1_000_000.0) * PRICE_OUTPUT_PER_M
    )
    return round(cost, 4)


def fmt_tokens(n: int) -> str:
    abs_n = abs(n)
    sign = "-" if n < 0 else ""
    if abs_n >= 1_000_000:
        return f"{sign}{abs_n / 1_000_000:.2f}M"
    if abs_n >= 1_000:
        return f"{sign}{abs_n / 1_000:.1f}k"
    return f"{sign}{abs_n}"


def fmt_signed_tokens(n: int) -> str:
    prefix = "+" if n > 0 else ""
    return f"{prefix}{fmt_tokens(n)}"


def _normalize_target(target: str) -> str:
    return " ".join(target.strip().lower().split())


def _detect_cache_busts(steps: List[StepRecord]) -> List[Anomaly]:
    anomalies: List[Anomaly] = []
    if len(steps) < 2:
        return anomalies

    in_busted_state = False
    healthy_history: List[float] = []

    for i, step in enumerate(steps):
        if step.input_total < 2_000:
            continue

        if i == 0:
            if step.cache_pct >= 60.0:
                healthy_history.append(step.cache_pct)
            continue

        prev = steps[i - 1]
        baseline_pct = (
            statistics.mean(healthy_history[-4:])
            if healthy_history
            else prev.cache_pct
        )

        # Recover from busted state once cache warms back up
        if in_busted_state and step.cache_pct >= 68.0:
            in_busted_state = False

        drop_pp = baseline_pct - step.cache_pct
        prev_drop_pp = prev.cache_pct - step.cache_pct
        prefix_changed = (
            bool(step.prefix_hash)
            and bool(prev.prefix_hash)
            and step.prefix_hash != prev.prefix_hash
        )

        is_bust = (
            not in_busted_state
            and baseline_pct >= 65.0
            and (drop_pp >= 35.0 or prev_drop_pp >= 35.0)
            and step.cache_pct < 50.0
            and step.input_new >= max(5_000, int(step.input_total * 0.25))
        ) or (
            not in_busted_state
            and prefix_changed
            and drop_pp >= 25.0
            and step.input_new >= 5_000
        )

        if is_bust:
            in_busted_state = True
            expected_cached = int(step.input_total * (baseline_pct / 100.0))
            missed_tokens = max(step.input_new, expected_cached - step.cache_read)
            metric_summary = f"{baseline_pct:.0f}% -> {step.cache_pct:.0f}%"
            tool_label = f"{step.tool}({step.target})" if step.target else step.tool

            cause_en = (
                f"Prefix hash changed ({prev.prefix_hash} -> {step.prefix_hash}), dropping cache hit from {metric_summary}."
                if prefix_changed
                else f"Cache hit collapsed from {metric_summary}; {fmt_tokens(step.input_new)} tokens re-prefilled uncached."
            )
            cause_zh = (
                f"前缀哈希变更（{prev.prefix_hash} -> {step.prefix_hash}），缓存命中率由 {metric_summary} 骤降。"
                if prefix_changed
                else f"缓存命中率由 {metric_summary} 骤降，{fmt_tokens(step.input_new)} Token 退化为未命中重算。"
            )

            evidence = [
                {"kind": "ctx", "text": f"prev step #{prev.step}: cache_read={prev.cache_read:,} ({prev.cache_pct:.1f}%)"},
                {"kind": "del", "text": f"- step #{step.step}: cache_read={step.cache_read:,} ({step.cache_pct:.1f}%)"},
                {"kind": "add", "text": f"+ uncached_in={step.input_new:,}, cache_write={step.cache_write:,}"},
            ]
            if step.summary:
                evidence.append({"kind": "meta", "text": f"  signal: {step.summary}"})

            anomalies.append(
                Anomaly(
                    kind="cache_bust",
                    step_start=step.step,
                    step_end=step.step,
                    severity="high" if drop_pp >= 50.0 or missed_tokens >= 50_000 else "medium",
                    wasted_tokens=missed_tokens,
                    metric_summary=metric_summary,
                    tool=tool_label,
                    cause_en=cause_en,
                    cause_zh=cause_zh,
                    evidence=evidence,
                )
            )
        elif step.cache_pct >= 65.0:
            healthy_history.append(step.cache_pct)

    return anomalies


def _detect_thrashing(steps: List[StepRecord]) -> List[Anomaly]:
    anomalies: List[Anomaly] = []
    if len(steps) < 3:
        return anomalies

    flagged_ranges: List[Tuple[int, int, str, str, int]] = []  # (start_idx, end_idx, tool_sig, reason_tag, repeats)
    window = 8
    n = len(steps)

    # Pattern A: same (tool, target) repeated >= 3 times within sliding window
    i = 0
    while i < n:
        sig = (steps[i].tool.lower(), _normalize_target(steps[i].target))
        if not sig[0] or sig[0] in ("model.turn", "assistant.response", "step"):
            i += 1
            continue

        # Collect matching indices starting from i within rolling stride <= 3
        matches = [i]
        last_idx = i
        j = i + 1
        while j < n and (j - last_idx) <= 3 and (j - i) < window:
            cand = (steps[j].tool.lower(), _normalize_target(steps[j].target))
            if cand == sig:
                matches.append(j)
                last_idx = j
            j += 1

        if len(matches) >= 3:
            span_start = matches[0]
            span_end = matches[-1]
            # Extend by 1 if immediately followed by a paired failing check step (e.g. edit -> test fail)
            if span_end + 1 < n:
                nxt = steps[span_end + 1]
                between_tools = {
                    (steps[k].tool.lower(), _normalize_target(steps[k].target))
                    for k in range(span_start, span_end + 1)
                    if k not in matches
                }
                nxt_sig = (nxt.tool.lower(), _normalize_target(nxt.target))
                if nxt_sig in between_tools and (nxt.status == "error" or len(between_tools) == 1):
                    span_end = span_end + 1

            # Distinguish real thrashing from healthy TDD (running tests between distinct file edits):
            # - Repeated file edits/writes to the SAME target (>= 3x) is thrashing.
            # - Repeated shell/exec/test runs are thrashing when >= 2 invocations fail (status == "error")
            #   or when the exact same command repeats >= 3 times consecutively without other edits.
            # - Read-only tools repeated >= 4x on the exact same target is thrashing.
            err_in_matches = sum(1 for k in matches if steps[k].status == "error")
            err_in_span = sum(1 for k in range(span_start, span_end + 1) if steps[k].status == "error")
            is_file_mutation = any(
                kw in sig[0] for kw in ("edit", "write", "patch", "replace", "apply")
            )
            is_exec = any(
                kw in sig[0] for kw in ("exec", "bash", "shell", "run", "command", "terminal")
            )
            # Check if intervening steps mutated distinct targets (healthy edit-test cycle)
            between_mutated_targets = {
                _normalize_target(steps[k].target)
                for k in range(span_start, span_end + 1)
                if k not in matches
                and any(kw in steps[k].tool.lower() for kw in ("edit", "write", "patch", "replace"))
            }

            is_real_thrash = False
            if is_file_mutation:
                is_real_thrash = True
            elif is_exec:
                if err_in_matches >= 2 or err_in_span >= 2:
                    is_real_thrash = True
                elif len(between_mutated_targets) == 0 and (span_end - span_start + 1) <= len(matches) + 1:
                    is_real_thrash = True
            elif err_in_span >= 2 or len(matches) >= 4:
                is_real_thrash = True

            if is_real_thrash:
                tool_desc = f"{steps[span_start].tool}({steps[span_start].target})" if steps[span_start].target else steps[span_start].tool
                flagged_ranges.append((span_start, span_end, tool_desc, "repeat", len(matches)))
                i = span_end + 1
                continue
        i += 1

    # Pattern B: >= 3 consecutive error steps
    run_start: Optional[int] = None
    for idx, step in enumerate(steps):
        if step.status == "error":
            if run_start is None:
                run_start = idx
        else:
            if run_start is not None and idx - run_start >= 3:
                tool_desc = steps[run_start].tool
                flagged_ranges.append((run_start, idx - 1, tool_desc, "errors", idx - run_start))
            run_start = None
    if run_start is not None and n - run_start >= 3:
        flagged_ranges.append((run_start, n - 1, steps[run_start].tool, "errors", n - run_start))

    if not flagged_ranges:
        return anomalies

    # Merge overlapping ranges
    flagged_ranges.sort(key=lambda x: (x[0], x[1]))
    merged: List[Tuple[int, int, str, str, int]] = [flagged_ranges[0]]
    for rng in flagged_ranges[1:]:
        prev_s, prev_e, prev_tool, prev_tag, prev_cnt = merged[-1]
        if rng[0] <= prev_e + 1:
            merged[-1] = (prev_s, max(prev_e, rng[1]), prev_tool, prev_tag, max(prev_cnt, rng[4]))
        else:
            merged.append(rng)

    for start_idx, end_idx, tool_desc, tag, count in merged:
        span_steps = steps[start_idx : end_idx + 1]
        burned = sum(s.total for s in span_steps)
        span_len = len(span_steps)
        err_count = sum(1 for s in span_steps if s.status == "error")

        if tag == "errors":
            metric_summary = f"{span_len} consecutive errors"
            cause_en = f"{span_len} consecutive failing tool calls without recovery, burning {fmt_tokens(burned)} tokens."
            cause_zh = f"连续 {span_len} 步工具执行失败且未跳出重试，空耗 {fmt_tokens(burned)} Token。"
        else:
            metric_summary = f"{count}x loop / {span_len} steps"
            cause_en = (
                f"Repeated {tool_desc} {count} times across {span_len} steps"
                + (f" ({err_count} errors)" if err_count else "")
                + f", burning {fmt_tokens(burned)} tokens."
            )
            cause_zh = (
                f"{tool_desc} 在 {span_len} 步内重复循环 {count} 次"
                + (f"（含 {err_count} 次失败）" if err_count else "")
                + f"，空耗 {fmt_tokens(burned)} Token。"
            )

        evidence = []
        for s in span_steps[:4]:
            kind = "del" if s.status == "error" else "ctx"
            evidence.append(
                {
                    "kind": kind,
                    "text": f"#{s.step:02d} {s.tool}({s.target}) -> {s.summary or s.status}",
                }
            )
        evidence.append(
            {
                "kind": "meta",
                "text": f"    burned: {burned:,} tokens across {span_len} steps",
            }
        )

        anomalies.append(
            Anomaly(
                kind="thrashing",
                step_start=span_steps[0].step,
                step_end=span_steps[-1].step,
                severity="high" if burned >= 150_000 or span_len >= 4 else "medium",
                wasted_tokens=burned,
                metric_summary=metric_summary,
                tool=tool_desc,
                cause_en=cause_en,
                cause_zh=cause_zh,
                evidence=evidence,
            )
        )

    return anomalies


def _detect_context_spikes(steps: List[StepRecord], bust_steps: set[int]) -> List[Anomaly]:
    anomalies: List[Anomaly] = []
    if len(steps) < 3:
        return anomalies

    pos_delta_pairs: List[Tuple[int, int]] = []
    for i in range(1, len(steps)):
        delta = steps[i].input_total - steps[i - 1].input_total
        if delta > 0:
            pos_delta_pairs.append((i, delta))

    median_input_total = statistics.median([s.input_total for s in steps])

    for i in range(1, len(steps)):
        step = steps[i]
        prev = steps[i - 1]
        if step.step in bust_steps:
            # Skip pure cache-bust where total context did not actually surge
            if step.input_total <= prev.input_total * 1.35:
                continue

        delta_ctx = step.input_total - prev.input_total
        if delta_ctx <= 0:
            continue

        other_pos = [d for idx_d, d in pos_delta_pairs if idx_d != i]
        median_delta = statistics.median(other_pos) if other_pos else 0.0
        pct_jump = (delta_ctx / prev.input_total) if prev.input_total > 0 else 0.0
        threshold_floor = max(35_000, int(median_delta * 3.0), int(median_input_total * 0.35))

        if delta_ctx >= threshold_floor and pct_jump >= 0.40:
            # Quantify carry-forward inflation on remaining steps
            tail_steps = steps[i + 1 :]
            carried_steps = sum(1 for ts in tail_steps if ts.input_total >= prev.input_total + int(delta_ctx * 0.5))
            carry_tax = delta_ctx + carried_steps * int(delta_ctx * 0.75)

            tool_label = f"{step.tool}({step.target})" if step.target else step.tool
            metric_summary = f"{fmt_tokens(prev.input_total)} -> {fmt_tokens(step.input_total)}"
            cause_en = (
                f"Single-step context jumped {fmt_signed_tokens(delta_ctx)} ({pct_jump * 100:.0f}%) via {tool_label}, "
                f"inflating {carried_steps} subsequent steps."
            )
            cause_zh = (
                f"单步上下文因 {tool_label} 激增 {fmt_signed_tokens(delta_ctx)}（+{pct_jump * 100:.0f}%），"
                f"并拖累后续 {carried_steps} 步持续膨胀。"
            )

            evidence = [
                {"kind": "ctx", "text": f"prev step #{prev.step}: input_total={prev.input_total:,}"},
                {"kind": "add", "text": f"+ step #{step.step}: input_total={step.input_total:,} ({fmt_signed_tokens(delta_ctx)})"},
                {"kind": "meta", "text": f"  carry inflation: ~{fmt_tokens(carry_tax)} tokens across {carried_steps + 1} steps"},
            ]
            if step.summary:
                evidence.append({"kind": "meta", "text": f"  detail: {step.summary}"})

            anomalies.append(
                Anomaly(
                    kind="context_spike",
                    step_start=step.step,
                    step_end=step.step,
                    severity="high" if delta_ctx >= 60_000 else "medium",
                    wasted_tokens=carry_tax,
                    metric_summary=metric_summary,
                    tool=tool_label,
                    cause_en=cause_en,
                    cause_zh=cause_zh,
                    evidence=evidence,
                )
            )

    return anomalies


def analyze_steps(
    steps: List[StepRecord],
    file_name: str = "session.jsonl",
    source_format: str = "generic",
    label: str = "Run",
    warnings: Optional[List[str]] = None,
    title: str = "",
) -> SessionReport:
    """Run all anomaly detectors and summarize a session."""
    # Ensure cumulative/computed fields are consistent
    cum = 0
    for idx, step in enumerate(steps, start=1):
        step.step = idx
        step.anomaly = None
        step.recompute(prev_cum=cum)
        cum = step.cum_tokens

    busts = _detect_cache_busts(steps)
    bust_step_nums = {a.step_start for a in busts}
    thrashes = _detect_thrashing(steps)
    spikes = _detect_context_spikes(steps, bust_step_nums)

    anomalies = sorted(
        busts + thrashes + spikes,
        key=lambda a: (a.step_start, a.kind),
    )

    # Tag each step with its primary anomaly kind
    for anom in anomalies:
        for step in steps:
            if anom.step_start <= step.step <= anom.step_end:
                if step.anomaly is None:
                    step.anomaly = anom.kind

    total_cache_read = sum(s.cache_read for s in steps)
    total_input_new = sum(s.input_new for s in steps)
    total_cache_write = sum(s.cache_write for s in steps)
    total_input = sum(s.input_total for s in steps)
    total_output = sum(s.output for s in steps)
    total_tokens = sum(s.total for s in steps)
    total_ms = sum(s.duration_ms for s in steps)

    cache_pct = round((total_cache_read / total_input) * 100.0, 1) if total_input > 0 else 0.0
    cost = estimate_cost_usd(total_cache_read, total_input_new, total_cache_write, total_output)

    summary = SessionSummary(
        label=label,
        file_name=file_name,
        source_format=source_format,
        steps=len(steps),
        total_tokens=total_tokens,
        cache_read=total_cache_read,
        input_new=total_input_new,
        cache_write=total_cache_write,
        input_total=total_input,
        output_tokens=total_output,
        cache_pct=cache_pct,
        duration_sec=round(total_ms / 1000.0, 1),
        estimated_cost_usd=cost,
        anomaly_count=len(anomalies),
        title=title or file_name,
    )

    return SessionReport(
        summary=summary,
        steps=steps,
        anomalies=anomalies,
        warnings=list(warnings or []),
    )
