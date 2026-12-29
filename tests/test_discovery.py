"""Synthetic unit tests for local session discovery, title cleaning, SQLite lookup, and dedup."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from trace_diff.discovery import clean_session_title, discover_local_sessions, resolve_session_title


class TestDiscoveryAndNaming(unittest.TestCase):
    def test_clean_session_title_strips_system_wrappers(self) -> None:
        raw_task = (
            "<USER_REQUEST>\n"
            "You are working inside Orca, a multi-agent IDE.\n"
            "Your coordinator's Orca session ID is: demo-coord\n"
            "=== TASK ===\n"
            "# Fix KV cache bust in auth middleware\n"
            "Details follow...\n"
            "</USER_REQUEST>"
        )
        self.assertEqual(clean_session_title(raw_task), "Fix KV cache bust in auth middleware")

        raw_subject = (
            "──── From: reviewer ────\n"
            "Subject: [Orca: task] Optimize token parser\n"
            "Body text here"
        )
        self.assertEqual(clean_session_title(raw_subject), "Optimize token parser")

        raw_xml = "<system-reminder>ignore me</system-reminder>\n[Orca: msg] Investigate memory spike"
        self.assertEqual(clean_session_title(raw_xml), "Investigate memory spike")

    def test_antigravity_sqlite_lookup_and_conversation_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "agy_home"
            brain = root / "brain"
            conv_id = "11111111-2222-3333-4444-555555555555"
            logs = brain / conv_id / ".system_generated" / "logs"
            chunks_full = logs / "chunks" / "transcript_full"
            chunks_short = logs / "chunks" / "transcript"
            chunks_full.mkdir(parents=True)
            chunks_short.mkdir(parents=True)

            sample_line = json.dumps(
                {
                    "type": "PLANNER_RESPONSE",
                    "input_tokens": 50000,
                    "cache_read_tokens": 45000,
                    "output_tokens": 500,
                    "tool_calls": [{"name": "read_file", "args": {"Path": "src/app.py"}}],
                }
            )
            (logs / "transcript_full.jsonl").write_text(sample_line + "\n", encoding="utf-8")
            (logs / "transcript.jsonl").write_text(sample_line + "\n", encoding="utf-8")
            (chunks_full / "00000000.jsonl").write_text(sample_line + "\n", encoding="utf-8")
            (chunks_full / "00000001.jsonl").write_text(sample_line + "\n", encoding="utf-8")
            (chunks_short / "00000000.jsonl").write_text(sample_line + "\n", encoding="utf-8")

            # Second conversation without DB entry -> fallback to USER_INPUT
            conv_id_2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            logs2 = brain / conv_id_2 / ".system_generated" / "logs"
            logs2.mkdir(parents=True)
            (logs2 / "transcript_full.jsonl").write_text(
                json.dumps(
                    {
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>\n=== TASK ===\n# Audit SQLite read-only mode\n</USER_REQUEST>",
                    }
                )
                + "\n"
                + sample_line
                + "\n",
                encoding="utf-8",
            )

            # Create synthetic conversation_summaries.db
            db_path = root / "conversation_summaries.db"
            con = sqlite3.connect(db_path)
            con.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, workspace_uris TEXT)"
            )
            con.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?)",
                (
                    conv_id,
                    "Refactor cache diagnostics",
                    "fallback preview",
                    json.dumps(["file:///workspace/chat-scratch/deadbeef", "file:///workspace/demo-project"]),
                ),
            )
            con.commit()
            con.close()

            sessions = discover_local_sessions(limit=10, extra_roots=[("antigravity", brain, (".jsonl",))])
            self.assertEqual(len(sessions), 2)
            by_id = {s["id"]: s for s in sessions}

            s1 = by_id[conv_id]
            self.assertEqual(s1["title"], "Refactor cache diagnostics")
            self.assertEqual(s1["project"], "demo-project")
            self.assertEqual(s1["name"], "transcript_full.jsonl")
            self.assertNotIn("chunks", s1["relative_path"])

            s2 = by_id[conv_id_2]
            self.assertEqual(s2["title"], "Audit SQLite read-only mode")

            # Direct path title resolution
            self.assertEqual(resolve_session_title(logs / "transcript_full.jsonl"), "Refactor cache diagnostics")
            self.assertEqual(resolve_session_title(logs2 / "transcript_full.jsonl"), "Audit SQLite read-only mode")

    def test_codex_sqlite_threads_and_session_meta_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codex_root = Path(tmp) / "codex_home"
            sess_dir = codex_root / "sessions" / "2026" / "12" / "29"
            sess_dir.mkdir(parents=True)

            tid1 = "12345678-1234-1234-1234-1234567890ab"
            f1 = sess_dir / f"rollout-2026-12-29T10-00-00-{tid1}.jsonl"
            f1.write_text(
                json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 50}}}})
                + "\n",
                encoding="utf-8",
            )

            tid2 = "abcdef01-2345-6789-abcd-ef0123456789"
            f2 = sess_dir / f"rollout-2026-12-29T10-05-00-{tid2}.jsonl"
            f2.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "session_meta", "payload": {"id": tid2, "cwd": "/repos/billing-api"}}),
                        json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Fix retry backoff in worker"}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            db_path = codex_root / "state_5.sqlite"
            con = sqlite3.connect(db_path)
            con.execute(
                "CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT, title TEXT, first_user_message TEXT, preview TEXT)"
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?)",
                (tid1, str(f1), "/repos/payments-core", "Debug token drift in checkout", "", ""),
            )
            con.commit()
            con.close()

            sessions = discover_local_sessions(limit=10, extra_roots=[("codex", codex_root / "sessions", (".jsonl",))])
            self.assertEqual(len(sessions), 2)
            by_id = {s["id"]: s for s in sessions}

            self.assertEqual(by_id[tid1]["title"], "Debug token drift in checkout")
            self.assertEqual(by_id[tid1]["project"], "payments-core")
            self.assertEqual(by_id[tid2]["title"], "Fix retry backoff in worker")
            self.assertEqual(by_id[tid2]["project"], "billing-api")
            self.assertEqual(resolve_session_title(f1), "Debug token drift in checkout")

    def test_claude_code_summary_and_first_user_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_root = Path(tmp) / ".claude" / "projects"
            repo_dir = proj_root / "workspace--search-engine"
            repo_dir.mkdir(parents=True)

            c1 = repo_dir / "sess-summary.jsonl"
            c1.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "summary", "summary": "Add BM25 ranking tests", "sessionId": "cl-1"}),
                        json.dumps({"type": "user", "cwd": "/work/search-engine", "message": {"role": "user", "content": "ignored because summary exists"}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            c2 = repo_dir / "sess-user.jsonl"
            c2.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "user", "isMeta": True, "sessionId": "cl-2", "message": {"role": "user", "content": "meta wrapper"}}),
                        json.dumps({"type": "user", "sessionId": "cl-2", "message": {"role": "user", "content": [{"type": "text", "text": "Profile cache misses on startup"}]}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            sessions = discover_local_sessions(limit=10, extra_roots=[("claude_code", proj_root, (".jsonl",))])
            self.assertEqual(len(sessions), 2)
            by_id = {s["id"]: s for s in sessions}

            self.assertEqual(by_id["cl-1"]["title"], "Add BM25 ranking tests")
            self.assertEqual(by_id["cl-1"]["project"], "search-engine")
            self.assertEqual(by_id["cl-2"]["title"], "Profile cache misses on startup")
            self.assertEqual(by_id["cl-2"]["project"], "search-engine")
            self.assertEqual(resolve_session_title(c1), "Add BM25 ranking tests")


if __name__ == "__main__":
    unittest.main()
