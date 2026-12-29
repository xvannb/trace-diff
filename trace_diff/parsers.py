"""Multi-format trace parser for Coding Agent session logs.

Supports:
- Codex CLI / Orca Codex JSONL (event_msg token_count, response_item function_call, token_usage_record)
- Claude Code JSONL (assistant message.usage + tool_use / tool_result blocks)
- Antigravity / Orca Transcript JSONL and account_ledgers JSON
- Generic trace-diff open JSONL / JSON format (OpenCode and custom exports)
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import StepRecord


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _parse_iso_ms(ts: Optional[str]) -> Optional[int]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        normalized = ts.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
        return int(dt.timestamp() * 1000)
    except (ValueError, TypeError):
        return None


def _truncate(text: str, max_len: int = 96) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1] + "…"


def _extract_target_from_args(args: Any) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        trimmed = args.strip()
        if trimmed.startswith("{") and trimmed.endswith("}"):
            try:
                args = json.loads(trimmed)
            except json.JSONDecodeError:
                return _truncate(trimmed)
        else:
            return _truncate(trimmed)
    if isinstance(args, dict):
        priority_keys = (
            "path",
            "file_path",
            "filePath",
            "target",
            "command",
            "cmd",
            "CommandLine",
            "Path",
            "TargetFile",
            "query",
            "Query",
            "pattern",
            "url",
            "Url",
            "SearchPath",
            "DirectoryPath",
        )
        for key in priority_keys:
            val = args.get(key)
            if val:
                return _truncate(str(val))
        for val in args.values():
            if isinstance(val, (str, int, float)) and str(val).strip():
                return _truncate(str(val))
    return ""


def _parse_json_or_jsonl(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    warnings: List[str] = []
    stripped = text.strip()
    if not stripped:
        return [], warnings

    # First try full JSON document (array or object)
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            doc = json.loads(stripped)
            if isinstance(doc, list):
                records = [r for r in doc if isinstance(r, dict)]
                return records, warnings
            if isinstance(doc, dict):
                return [doc], warnings
        except json.JSONDecodeError:
            pass

    # Parse as JSONL line by line with fault tolerance
    records = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
            else:
                warnings.append(f"Line {line_no}: ignored non-object JSON value")
        except json.JSONDecodeError as exc:
            warnings.append(f"Line {line_no}: skipped malformed JSON ({exc.msg})")
    return records, warnings


def detect_format(records: List[Dict[str, Any]]) -> str:
    """Detect source log format from parsed JSON objects."""
    if not records:
        return "generic"

    # Single-object containers
    if len(records) == 1:
        root = records[0]
        if isinstance(root.get("steps"), list):
            return "generic"
        if isinstance(root.get("ledger"), list) or isinstance(root.get("entries"), list) or isinstance(root.get("events"), list):
            sample_list = root.get("ledger") or root.get("entries") or root.get("events") or []
            if sample_list and isinstance(sample_list[0], dict):
                if any(k in sample_list[0] for k in ("promptTokenCount", "cachedContentTokenCount", "usageMetadata", "model", "account_id")):
                    return "antigravity"
                if any(k in sample_list[0] for k in ("cache_read", "cacheRead", "input_new", "inputNew", "input_tokens")):
                    return "generic"

    codex_hits = 0
    claude_hits = 0
    agy_hits = 0
    generic_hits = 0

    for rec in records[:60]:
        rtype = str(rec.get("type", ""))
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}

        # Codex CLI / Orca Codex markers
        if rtype in ("event_msg", "response_item", "session_meta", "turn_context", "token_usage_record", "turn.completed", "item.completed"):
            codex_hits += 2
        if payload.get("type") in ("token_count", "function_call", "function_call_output", "custom_tool_call"):
            codex_hits += 3
        if "cached_input_tokens" in rec or "last_token_usage" in payload or "total_token_usage" in payload:
            codex_hits += 2

        # Claude Code markers
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
        if rtype in ("assistant", "user") and isinstance(rec.get("message"), dict):
            claude_hits += 2
        if "cache_read_input_tokens" in usage or "cache_creation_input_tokens" in usage:
            claude_hits += 3
        if isinstance(msg.get("content"), list) and any(
            isinstance(b, dict) and b.get("type") in ("tool_use", "tool_result")
            for b in msg["content"]
        ):
            claude_hits += 2

        # Antigravity / Orca Transcript markers
        if "usageMetadata" in rec or "usage_metadata" in rec:
            agy_hits += 3
        if any(k in rec for k in ("promptTokenCount", "cachedContentTokenCount", "candidatesTokenCount", "cache_read_tokens")):
            agy_hits += 3
        if rtype in ("PLANNER_RESPONSE", "USER_INPUT", "SYSTEM_MESSAGE"):
            agy_hits += 3
        if rec.get("kind") in ("tool_call", "tool_response", "model_turn", "turn") or "functionCall" in rec or "tool_calls" in rec:
            agy_hits += 2
        if "conversation_id" in rec and ("tool_name" in rec or "usage" in rec):
            agy_hits += 2

        # Generic trace-diff open format markers
        if any(k in rec for k in ("cacheRead", "cache_read", "inputNew", "input_new", "cacheWrite", "cache_write")):
            generic_hits += 3
        if "tool" in rec and ("tokens" in rec or "input_tokens" in rec or "output" in rec):
            generic_hits += 1

    scores = {
        "codex": codex_hits,
        "claude_code": claude_hits,
        "antigravity": agy_hits,
        "generic": generic_hits,
    }
    best_fmt = max(scores, key=lambda k: scores[k])
    if scores[best_fmt] == 0:
        return "generic"
    return best_fmt


def _parse_codex(records: List[Dict[str, Any]]) -> List[StepRecord]:
    steps: List[StepRecord] = []
    pending_tool: str = "model.turn"
    pending_target: str = ""
    pending_status: str = "ok"
    pending_error: Optional[str] = None
    pending_summary: str = ""
    prev_total_usage: Optional[Dict[str, int]] = None
    prev_ts_ms: Optional[int] = None
    call_id_map: Dict[str, Tuple[str, str]] = {}

    for rec in records:
        rtype = str(rec.get("type", ""))
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ts_ms = _parse_iso_ms(ts)

        # Tool calls inside response_item
        if rtype == "response_item":
            ptype = str(payload.get("type", ""))
            if ptype in ("function_call", "custom_tool_call"):
                name = str(payload.get("name") or payload.get("tool") or "tool")
                args = payload.get("arguments") or payload.get("input") or {}
                target = _extract_target_from_args(args)
                pending_tool = name
                pending_target = target
                call_id = str(payload.get("call_id") or "")
                if call_id:
                    call_id_map[call_id] = (name, target)
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                out_text = str(payload.get("output") or "")
                call_id = str(payload.get("call_id") or "")
                if call_id in call_id_map and pending_tool == "model.turn":
                    pending_tool, pending_target = call_id_map[call_id]
                lowered = out_text.lower()
                if (
                    "exit code: 1" in lowered
                    or "exit code: 2" in lowered
                    or "command failed" in lowered
                    or "traceback" in lowered
                    or "error:" in lowered
                    or payload.get("is_error") is True
                ):
                    pending_status = "error"
                    pending_error = _truncate(out_text, 120)
                if out_text:
                    pending_summary = _truncate(out_text, 100)
            continue

        # Flat item.completed format (newer Codex JSON events)
        if rtype == "item.completed":
            item = rec.get("item") if isinstance(rec.get("item"), dict) else payload
            if item.get("type") in ("command_execution", "mcp_tool_call", "tool_call"):
                pending_tool = str(item.get("tool") or item.get("name") or item.get("type"))
                pending_target = _extract_target_from_args(item.get("command") or item.get("arguments") or item.get("input"))
                exit_code = item.get("exit_code")
                if isinstance(exit_code, int) and exit_code != 0:
                    pending_status = "error"
                    pending_error = f"exit code {exit_code}"
                out_text = str(item.get("aggregated_output") or item.get("output") or "")
                if out_text:
                    pending_summary = _truncate(out_text, 100)
            continue

        # Usage records: event_msg(token_count), token_usage_record, turn.completed
        usage_dict: Optional[Dict[str, Any]] = None
        is_cumulative = False

        if rtype == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
            if isinstance(info.get("last_token_usage"), dict):
                usage_dict = info["last_token_usage"]
            elif isinstance(info.get("total_token_usage"), dict):
                usage_dict = info["total_token_usage"]
                is_cumulative = True
        elif rtype in ("token_usage_record", "turn.completed"):
            if isinstance(rec.get("usage"), dict):
                usage_dict = rec["usage"]
            elif isinstance(payload.get("usage"), dict):
                usage_dict = payload["usage"]
            else:
                usage_dict = rec
            if rec.get("tool"):
                pending_tool = str(rec["tool"])
            if rec.get("target"):
                pending_target = _truncate(str(rec["target"]))

        if usage_dict is None:
            continue

        raw_in = _safe_int(usage_dict.get("input_tokens"))
        raw_cached = _safe_int(
            usage_dict.get("cached_input_tokens", usage_dict.get("cache_read_input_tokens", 0))
        )
        raw_write = _safe_int(usage_dict.get("cache_creation_input_tokens", 0))
        raw_out = _safe_int(usage_dict.get("output_tokens")) + _safe_int(
            usage_dict.get("reasoning_output_tokens", 0)
        )

        if is_cumulative:
            cur = {
                "in": raw_in,
                "cached": raw_cached,
                "write": raw_write,
                "out": raw_out,
            }
            if prev_total_usage is not None:
                d_in = max(0, cur["in"] - prev_total_usage["in"])
                d_cached = max(0, cur["cached"] - prev_total_usage["cached"])
                d_write = max(0, cur["write"] - prev_total_usage["write"])
                d_out = max(0, cur["out"] - prev_total_usage["out"])
            else:
                d_in, d_cached, d_write, d_out = raw_in, raw_cached, raw_write, raw_out
            prev_total_usage = cur
            raw_in, raw_cached, raw_write, raw_out = d_in, d_cached, d_write, d_out

        # Skip duplicate/empty zero token pings
        if raw_in == 0 and raw_cached == 0 and raw_out == 0:
            continue

        # In Codex/OpenAI usage, input_tokens includes cached_input_tokens
        input_new = max(0, raw_in - raw_cached)
        duration_ms = _safe_int(rec.get("duration_ms", payload.get("duration_ms", 0)))
        if duration_ms == 0 and ts_ms is not None and prev_ts_ms is not None:
            duration_ms = max(0, min(600_000, ts_ms - prev_ts_ms))
        if ts_ms is not None:
            prev_ts_ms = ts_ms

        steps.append(
            StepRecord(
                step=len(steps) + 1,
                tool=pending_tool,
                target=pending_target,
                cache_read=raw_cached,
                input_new=input_new,
                cache_write=raw_write,
                output=raw_out,
                duration_ms=duration_ms,
                status=pending_status,
                timestamp=ts,
                summary=pending_summary or f"{pending_tool}({pending_target})".rstrip("()"),
                error_message=pending_error,
            )
        )
        pending_tool = "model.turn"
        pending_target = ""
        pending_status = "ok"
        pending_error = None
        pending_summary = ""

    return steps


def _parse_claude_code(records: List[Dict[str, Any]]) -> List[StepRecord]:
    steps: List[StepRecord] = []
    tool_use_to_step_idx: Dict[str, int] = {}
    prev_ts_ms: Optional[int] = None

    for rec in records:
        rtype = str(rec.get("type", ""))
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        role = str(msg.get("role") or rtype)
        content = msg.get("content")
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ts_ms = _parse_iso_ms(ts)

        # Attach tool_result errors/summaries back to the originating assistant step
        if role == "user" and isinstance(content, list):
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                tuid = str(block.get("tool_use_id") or "")
                idx = tool_use_to_step_idx.get(tuid)
                if idx is None or idx >= len(steps):
                    continue
                step = steps[idx]
                raw_out = block.get("content", "")
                if isinstance(raw_out, list):
                    raw_out = " ".join(
                        str(item.get("text", "")) for item in raw_out if isinstance(item, dict)
                    )
                out_str = str(raw_out)
                if block.get("is_error") is True:
                    step.status = "error"
                    step.error_message = _truncate(out_str or "tool_result error", 120)
                if out_str and (not step.summary or step.summary.startswith(step.tool)):
                    step.summary = _truncate(out_str, 100)
            continue

        if role != "assistant":
            continue

        usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
        if not usage:
            continue

        cache_read = _safe_int(usage.get("cache_read_input_tokens", 0))
        cache_write = _safe_int(usage.get("cache_creation_input_tokens", 0))
        input_new = _safe_int(usage.get("input_tokens", 0))
        output = _safe_int(usage.get("output_tokens", 0))

        if cache_read == 0 and cache_write == 0 and input_new == 0 and output == 0:
            continue

        tool_name = "assistant.response"
        target = ""
        tool_ids: List[str] = []
        if isinstance(content, list):
            tool_blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
            if tool_blocks:
                first = tool_blocks[0]
                tool_name = str(first.get("name") or "tool_use")
                target = _extract_target_from_args(first.get("input"))
                for b in tool_blocks:
                    if b.get("id"):
                        tool_ids.append(str(b["id"]))

        duration_ms = _safe_int(rec.get("durationMs", rec.get("duration_ms", 0)))
        if duration_ms == 0 and ts_ms is not None and prev_ts_ms is not None:
            duration_ms = max(0, min(600_000, ts_ms - prev_ts_ms))
        if ts_ms is not None:
            prev_ts_ms = ts_ms

        idx = len(steps)
        steps.append(
            StepRecord(
                step=idx + 1,
                tool=tool_name,
                target=target,
                cache_read=cache_read,
                input_new=input_new,
                cache_write=cache_write,
                output=output,
                duration_ms=duration_ms,
                status="ok",
                timestamp=ts,
                summary=f"{tool_name}({target})" if target else tool_name,
            )
        )
        for tid in tool_ids:
            tool_use_to_step_idx[tid] = idx

    return steps


def _parse_antigravity(records: List[Dict[str, Any]]) -> List[StepRecord]:
    # Flatten container JSON (e.g. account_ledgers/*.json)
    items: List[Dict[str, Any]] = []
    for rec in records:
        if isinstance(rec.get("entries"), list):
            items.extend([x for x in rec["entries"] if isinstance(x, dict)])
        elif isinstance(rec.get("events"), list):
            items.extend([x for x in rec["events"] if isinstance(x, dict)])
        elif isinstance(rec.get("ledger"), list):
            items.extend([x for x in rec["ledger"] if isinstance(x, dict)])
        else:
            items.append(rec)

    steps: List[StepRecord] = []
    prev_ts_ms: Optional[int] = None

    for rec in items:
        usage = (
            rec.get("usageMetadata")
            or rec.get("usage_metadata")
            or rec.get("usage")
            or rec
        )
        if not isinstance(usage, dict):
            continue

        # Gemini / Antigravity usageMetadata fields
        prompt_total = _safe_int(
            usage.get("promptTokenCount", usage.get("input_tokens", usage.get("inputTokens", 0)))
        )
        cache_read = _safe_int(
            usage.get(
                "cachedContentTokenCount",
                usage.get("cache_read_tokens", usage.get("cached_tokens", usage.get("cacheRead", 0))),
            )
        )
        cache_write = _safe_int(
            usage.get("cacheWriteTokenCount", usage.get("cache_write_tokens", usage.get("cacheWrite", 0)))
        )
        output = _safe_int(
            usage.get("candidatesTokenCount", usage.get("output_tokens", usage.get("outputTokens", 0)))
        ) + _safe_int(usage.get("thoughtsTokenCount", 0))

        # Check explicit uncached field if present
        if "input_new" in usage or "uncached_input_tokens" in usage:
            input_new = _safe_int(usage.get("input_new", usage.get("uncached_input_tokens", 0)))
        else:
            input_new = max(0, prompt_total - cache_read - cache_write)

        if cache_read == 0 and input_new == 0 and cache_write == 0 and output == 0:
            continue

        tool_name = str(rec.get("tool") or rec.get("tool_name") or "")
        target = _extract_target_from_args(rec.get("target") or rec.get("args") or rec.get("arguments"))

        if not tool_name:
            fc = rec.get("functionCall")
            if isinstance(fc, dict):
                tool_name = str(fc.get("name") or "tool")
                target = target or _extract_target_from_args(fc.get("args"))
            elif isinstance(rec.get("tool_calls"), list) and rec["tool_calls"]:
                first_tc = rec["tool_calls"][0]
                if isinstance(first_tc, dict):
                    fn = first_tc.get("function") if isinstance(first_tc.get("function"), dict) else first_tc
                    tool_name = str(fn.get("name") or first_tc.get("name") or "tool")
                    target = target or _extract_target_from_args(fn.get("arguments") or fn.get("args"))

        if not tool_name:
            tool_name = str(rec.get("kind") or rec.get("role") or "model.turn")

        status = "error" if rec.get("error") or rec.get("status") in ("error", "failed", "fault", "ERROR") else "ok"
        error_msg = _truncate(str(rec["error"]), 120) if rec.get("error") else None
        raw_ts = rec.get("timestamp") or rec.get("created_at")
        ts = raw_ts if isinstance(raw_ts, str) else None
        ts_ms = _parse_iso_ms(ts)
        duration_ms = _safe_int(rec.get("duration_ms", rec.get("latency_ms", rec.get("ms", 0))))
        if duration_ms == 0 and ts_ms is not None and prev_ts_ms is not None:
            duration_ms = max(0, min(600_000, ts_ms - prev_ts_ms))
        if ts_ms is not None:
            prev_ts_ms = ts_ms

        steps.append(
            StepRecord(
                step=len(steps) + 1,
                tool=tool_name,
                target=target,
                cache_read=cache_read,
                input_new=input_new,
                cache_write=cache_write,
                output=output,
                duration_ms=duration_ms,
                status=status,
                timestamp=ts,
                summary=_truncate(str(rec.get("summary") or rec.get("diff") or f"{tool_name}({target})"), 100),
                error_message=error_msg,
                prefix_hash=str(rec["prefix_hash"]) if rec.get("prefix_hash") else None,
            )
        )

    return steps


def _parse_generic(records: List[Dict[str, Any]]) -> List[StepRecord]:
    items: List[Dict[str, Any]] = []
    for rec in records:
        if isinstance(rec.get("steps"), list):
            items.extend([x for x in rec["steps"] if isinstance(x, dict)])
        elif isinstance(rec.get("events"), list):
            items.extend([x for x in rec["events"] if isinstance(x, dict)])
        else:
            items.append(rec)

    steps: List[StepRecord] = []
    for rec in items:
        usage = rec.get("usage") if isinstance(rec.get("usage"), dict) else rec
        cache_read = _safe_int(
            usage.get("cache_read", usage.get("cacheRead", usage.get("cached_tokens", usage.get("cached_input_tokens", 0))))
        )
        cache_write = _safe_int(
            usage.get("cache_write", usage.get("cacheWrite", usage.get("cache_creation_input_tokens", 0)))
        )
        if any(k in usage for k in ("input_new", "inputNew", "uncached_input")):
            input_new = _safe_int(usage.get("input_new", usage.get("inputNew", usage.get("uncached_input", 0))))
        else:
            raw_in = _safe_int(usage.get("input_tokens", usage.get("input", 0)))
            # If input_tokens appears to be total input including cache_read
            input_new = max(0, raw_in - cache_read) if raw_in >= cache_read and cache_read > 0 and "cached_input_tokens" in usage else raw_in
        output = _safe_int(usage.get("output", usage.get("output_tokens", 0)))

        if cache_read == 0 and input_new == 0 and cache_write == 0 and output == 0:
            continue

        tool = str(rec.get("tool") or rec.get("name") or rec.get("action") or "step")
        target = _extract_target_from_args(rec.get("target") or rec.get("args") or rec.get("path") or rec.get("command"))
        raw_status = str(rec.get("status") or "ok").lower()
        status = "error" if raw_status in ("error", "failed", "err") or rec.get("is_error") else (
            "warn" if raw_status in ("warn", "warning") else "ok"
        )
        error_msg = str(rec["error_message"]) if rec.get("error_message") else (
            str(rec["error"]) if rec.get("error") else None
        )
        summary = str(rec.get("summary") or rec.get("diff") or "")
        if not summary:
            summary = f"{tool}({target})" if target else tool

        steps.append(
            StepRecord(
                step=len(steps) + 1,
                tool=tool,
                target=target,
                cache_read=cache_read,
                input_new=input_new,
                cache_write=cache_write,
                output=output,
                duration_ms=_safe_int(rec.get("duration_ms", rec.get("ms", 0))),
                status=status,
                timestamp=str(rec["timestamp"]) if rec.get("timestamp") else None,
                summary=_truncate(summary, 120),
                error_message=_truncate(error_msg, 120) if error_msg else None,
                prefix_hash=str(rec["prefix_hash"]) if rec.get("prefix_hash") else None,
            )
        )
    return steps


def parse_trace_text(
    text: str,
    file_name: str = "trace.jsonl",
    force_format: Optional[str] = None,
) -> Tuple[List[StepRecord], str, List[str]]:
    """Parse raw JSONL/JSON text into normalized StepRecord list.

    Returns (steps, detected_format, warnings).
    """
    records, warnings = _parse_json_or_jsonl(text)
    fmt = force_format or detect_format(records)

    parser_map = {
        "codex": _parse_codex,
        "claude_code": _parse_claude_code,
        "antigravity": _parse_antigravity,
        "generic": _parse_generic,
    }
    steps = parser_map.get(fmt, _parse_generic)(records)

    # Fallback: if detected format yielded zero steps, try generic
    if not steps and fmt != "generic":
        fallback_steps = _parse_generic(records)
        if fallback_steps:
            steps = fallback_steps
            fmt = "generic"

    cum = 0
    for idx, step in enumerate(steps, start=1):
        step.step = idx
        step.recompute(prev_cum=cum)
        cum = step.cum_tokens

    return steps, fmt, warnings


class FileTooLargeError(ValueError):
    """Raised when a trace file exceeds the configured byte size limit."""


def parse_trace_file(
    path: str | os.PathLike[str],
    force_format: Optional[str] = None,
    max_bytes: Optional[int] = None,
) -> Tuple[List[StepRecord], str, List[str]]:
    """Read and parse a local trace file."""
    file_path = Path(path)
    if max_bytes is not None:
        size = file_path.stat().st_size
        if size > max_bytes:
            raise FileTooLargeError(f"File exceeds {max_bytes} byte limit")
    text = file_path.read_text(encoding="utf-8", errors="replace")
    return parse_trace_text(text, file_name=file_path.name, force_format=force_format)
