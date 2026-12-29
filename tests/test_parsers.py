"""Unit tests for multi-format trace parsers."""

from __future__ import annotations

import json
import unittest

from trace_diff.parsers import parse_trace_text


class TestParsers(unittest.TestCase):
    def test_codex_jsonl_last_token_usage_and_tool_errors(self) -> None:
        lines = [
            json.dumps({"type": "session_meta", "payload": {"id": "sess-1"}}),
            json.dumps(
                {
                    "type": "response_item",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "payload": {
                        "type": "function_call",
                        "call_id": "c1",
                        "name": "shell_command",
                        "arguments": json.dumps({"command": "pytest tests/"}),
                    },
                }
            ),
            json.dumps(
                {
                    "type": "response_item",
                    "timestamp": "2026-01-01T10:00:02Z",
                    "payload": {
                        "type": "function_call_output",
                        "call_id": "c1",
                        "output": "exit code: 1\nAssertionError: mismatch",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "event_msg",
                    "timestamp": "2026-01-01T10:00:03Z",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {
                                "input_tokens": 100000,
                                "cached_input_tokens": 85000,
                                "output_tokens": 1200,
                                "reasoning_output_tokens": 300,
                            }
                        },
                    },
                }
            ),
            json.dumps(
                {
                    "type": "event_msg",
                    "timestamp": "2026-01-01T10:00:06Z",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {
                                "input_tokens": 110000,
                                "cached_input_tokens": 99000,
                                "output_tokens": 900,
                            }
                        },
                    },
                }
            ),
        ]
        steps, fmt, warnings = parse_trace_text("\n".join(lines))
        self.assertEqual(fmt, "codex")
        self.assertEqual(warnings, [])
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].tool, "shell_command")
        self.assertEqual(steps[0].target, "pytest tests/")
        self.assertEqual(steps[0].status, "error")
        self.assertEqual(steps[0].cache_read, 85000)
        self.assertEqual(steps[0].input_new, 15000)
        self.assertEqual(steps[0].output, 1500)
        self.assertAlmostEqual(steps[0].cache_pct, 85.0)
        self.assertEqual(steps[1].duration_ms, 3000)

    def test_codex_cumulative_total_usage_diffing(self) -> None:
        lines = [
            json.dumps(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {"total_token_usage": {"input_tokens": 50000, "cached_input_tokens": 40000, "output_tokens": 500}},
                    },
                }
            ),
            json.dumps(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {"total_token_usage": {"input_tokens": 110000, "cached_input_tokens": 95000, "output_tokens": 1200}},
                    },
                }
            ),
        ]
        steps, fmt, _ = parse_trace_text("\n".join(lines))
        self.assertEqual(fmt, "codex")
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[1].cache_read, 55000)
        self.assertEqual(steps[1].input_new, 5000)
        self.assertEqual(steps[1].output, 700)

    def test_claude_code_jsonl_usage_and_tool_result_error(self) -> None:
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "message": {
                        "role": "assistant",
                        "usage": {
                            "input_tokens": 4000,
                            "cache_read_input_tokens": 92000,
                            "cache_creation_input_tokens": 4000,
                            "output_tokens": 1100,
                        },
                        "content": [
                            {"type": "tool_use", "id": "tu_1", "name": "Edit", "input": {"file_path": "src/app.py"}}
                        ],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-01-01T10:00:02Z",
                    "message": {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": "tu_1", "is_error": True, "content": "Target string not found"}
                        ],
                    },
                }
            ),
        ]
        steps, fmt, warnings = parse_trace_text("\n".join(lines))
        self.assertEqual(fmt, "claude_code")
        self.assertEqual(warnings, [])
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].tool, "Edit")
        self.assertEqual(steps[0].target, "src/app.py")
        self.assertEqual(steps[0].status, "error")
        self.assertEqual(steps[0].cache_read, 92000)
        self.assertEqual(steps[0].input_new, 4000)
        self.assertEqual(steps[0].cache_write, 4000)
        self.assertAlmostEqual(steps[0].cache_pct, 92.0)

    def test_antigravity_transcript_and_ledger(self) -> None:
        transcript = "\n".join(
            [
                json.dumps(
                    {
                        "kind": "tool_call",
                        "functionCall": {"name": "read_file", "args": {"Path": "src/main.py"}},
                        "usageMetadata": {
                            "promptTokenCount": 100000,
                            "cachedContentTokenCount": 88000,
                            "candidatesTokenCount": 1000,
                            "thoughtsTokenCount": 500,
                        },
                        "duration_ms": 1800,
                    }
                )
            ]
        )
        steps, fmt, _ = parse_trace_text(transcript)
        self.assertEqual(fmt, "antigravity")
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].tool, "read_file")
        self.assertEqual(steps[0].target, "src/main.py")
        self.assertEqual(steps[0].cache_read, 88000)
        self.assertEqual(steps[0].input_new, 12000)
        self.assertEqual(steps[0].output, 1500)

        ledger = json.dumps(
            {
                "entries": [
                    {
                        "tool": "run_command",
                        "target": "npm test",
                        "promptTokenCount": 50000,
                        "cachedContentTokenCount": 45000,
                        "candidatesTokenCount": 800,
                    }
                ]
            }
        )
        l_steps, l_fmt, _ = parse_trace_text(ledger)
        self.assertEqual(l_fmt, "antigravity")
        self.assertEqual(len(l_steps), 1)
        self.assertEqual(l_steps[0].cache_read, 45000)

    def test_generic_open_format_and_malformed_line_resilience(self) -> None:
        text = "\n".join(
            [
                "",
                "not valid json {{{",
                "12345",
                json.dumps({"tool": "fs.read", "target": "README.md", "cache_read": 30000, "input_new": 5000, "output": 400}),
                json.dumps({"tool": "fs.edit", "target": "README.md", "cache_read": 34000, "input_new": 2000, "output": 600}),
            ]
        )
        steps, fmt, warnings = parse_trace_text(text)
        self.assertEqual(fmt, "generic")
        self.assertEqual(len(steps), 2)
        self.assertEqual(len(warnings), 2)
        self.assertEqual(steps[1].cum_tokens, steps[0].total + steps[1].total)


if __name__ == "__main__":
    unittest.main()
