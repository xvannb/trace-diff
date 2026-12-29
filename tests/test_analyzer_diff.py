"""Unit tests for anomaly detectors, diff engine, and read-only discovery."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from trace_diff.analyzer import analyze_steps
from trace_diff.diff import diff_sessions
from trace_diff.discovery import discover_local_sessions, load_demo_texts
from trace_diff.models import StepRecord
from trace_diff.parsers import parse_trace_text


class TestAnalyzerAndDiff(unittest.TestCase):
    def test_demo_exact_metrics_and_anomalies(self) -> None:
        text_a, text_b = load_demo_texts()
        sa, fa, _ = parse_trace_text(text_a, file_name="baseline_fix_auth.jsonl")
        sb, fb, _ = parse_trace_text(text_b, file_name="regression_fix_auth.jsonl")
        rep_a = analyze_steps(sa, file_name="baseline_fix_auth.jsonl", source_format=fa, label="Run A")
        rep_b = analyze_steps(sb, file_name="regression_fix_auth.jsonl", source_format=fb, label="Run B")
        diff = diff_sessions(rep_a, rep_b)

        self.assertEqual(rep_a.summary.steps, 14)
        self.assertEqual(rep_a.summary.total_tokens, 1_840_000)
        self.assertAlmostEqual(rep_a.summary.cache_pct, 92.0)
        self.assertEqual(rep_a.summary.anomaly_count, 0)

        self.assertEqual(rep_b.summary.steps, 29)
        self.assertEqual(rep_b.summary.total_tokens, 4_620_000)
        self.assertAlmostEqual(rep_b.summary.cache_pct, 41.0)
        self.assertEqual(rep_b.summary.anomaly_count, 3)

        kinds = [(a.kind, a.step_start, a.step_end) for a in rep_b.anomalies]
        self.assertEqual(
            kinds,
            [
                ("cache_bust", 9, 9),
                ("thrashing", 14, 19),
                ("context_spike", 22, 22),
            ],
        )

        self.assertEqual(diff.delta.steps, 15)
        self.assertEqual(diff.delta.total_tokens, 2_780_000)
        self.assertAlmostEqual(diff.delta.cache_pct, -51.0)
        self.assertEqual(diff.delta.divergence_step, 9)

    def test_detects_consecutive_error_thrashing(self) -> None:
        steps = [
            StepRecord(1, "shell.exec", "build", 50000, 4000, 0, 500, status="error"),
            StepRecord(2, "shell.exec", "build", 51000, 4000, 0, 500, status="error"),
            StepRecord(3, "shell.exec", "build", 52000, 4000, 0, 500, status="error"),
        ]
        rep = analyze_steps(steps)
        self.assertEqual(len(rep.anomalies), 1)
        self.assertEqual(rep.anomalies[0].kind, "thrashing")
        self.assertEqual((rep.anomalies[0].step_start, rep.anomalies[0].step_end), (1, 3))

    def test_detects_context_spike_only_on_real_jump(self) -> None:
        steps = [
            StepRecord(1, "fs.read", "a.py", 40000, 5000, 0, 500),
            StepRecord(2, "fs.read", "b.py", 45000, 4000, 0, 500),
            StepRecord(3, "shell.exec", "dump_all", 45000, 120000, 10000, 800),
            StepRecord(4, "fs.edit", "a.py", 145000, 15000, 0, 600),
        ]
        rep = analyze_steps(steps)
        spike_kinds = [a for a in rep.anomalies if a.kind == "context_spike"]
        self.assertEqual(len(spike_kinds), 1)
        self.assertEqual(spike_kinds[0].step_start, 3)

    def test_detects_cache_bust_and_recovery_then_second_bust(self) -> None:
        steps = [
            StepRecord(1, "fs.read", "a.py", 90000, 5000, 0, 500),
            StepRecord(2, "fs.read", "b.py", 92000, 4000, 0, 500),
            StepRecord(3, "fs.read", "c.py", 10000, 88000, 5000, 500),  # bust 1
            StepRecord(4, "fs.read", "d.py", 20000, 78000, 5000, 500),  # still busted -> no duplicate
            StepRecord(5, "fs.read", "e.py", 85000, 12000, 2000, 500),  # recovered >= 68%
            StepRecord(6, "fs.read", "f.py", 88000, 10000, 2000, 500),  # healthy
            StepRecord(7, "fs.read", "g.py", 12000, 90000, 4000, 500),  # bust 2
        ]
        rep = analyze_steps(steps)
        busts = [a.step_start for a in rep.anomalies if a.kind == "cache_bust"]
        self.assertEqual(busts, [3, 7])

    def test_discovery_read_only_and_missing_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "s1.jsonl"
            p2 = root / "sub" / "s2.jsonl"
            p2.parent.mkdir()
            p1.write_text('{"tool":"a","input_new":100}\n', encoding="utf-8")
            p2.write_text('{"tool":"b","input_new":200}\n', encoding="utf-8")

            missing = root / "does_not_exist"
            found = discover_local_sessions(
                limit=10,
                extra_roots=[
                    ("codex", root, (".jsonl",)),
                    ("claude_code", missing, (".jsonl",)),
                ],
            )
            self.assertEqual(len(found), 2)
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
