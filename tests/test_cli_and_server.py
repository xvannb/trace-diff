"""Integration tests for CLI commands and local HTTP server API."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from trace_diff.cli import main as cli_main
from trace_diff.server import create_server


class TestCLI(unittest.TestCase):
    def test_cli_demo_json_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            export_file = Path(tmp) / "report.html"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--demo", "--json", "--lang", "en", "--export", str(export_file)])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["mode"], "diff")
            self.assertEqual(payload["run_b"]["summary"]["total_tokens"], 4_620_000)

            html_text = export_file.read_text(encoding="utf-8")
            self.assertIn("<svg", html_text)
            self.assertIn("Cache Bust", html_text)

    def test_cli_single_and_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "one.jsonl"
            trace_path.write_text(
                json.dumps({"tool": "fs.read", "target": "app.py", "cache_read": 20000, "input_new": 2000, "output": 300})
                + "\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([str(trace_path), "--lang", "zh"])
            self.assertEqual(rc, 0)
            self.assertIn("单次诊断", buf.getvalue())

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_missing = cli_main([str(Path(tmp) / "missing.jsonl")])
            self.assertEqual(rc_missing, 2)

    def test_cli_two_file_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pa = Path(tmp) / "a.jsonl"
            pb = Path(tmp) / "b.jsonl"
            pa.write_text(
                json.dumps({"tool": "fs.read", "target": "x.py", "cache_read": 90000, "input_new": 5000, "output": 400})
                + "\n",
                encoding="utf-8",
            )
            pb.write_text(
                "\n".join(
                    [
                        json.dumps({"tool": "fs.read", "target": "x.py", "cache_read": 90000, "input_new": 5000, "output": 400}),
                        json.dumps({"tool": "fs.read", "target": "y.py", "cache_read": 10000, "input_new": 85000, "output": 500}),
                    ]
                ),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([str(pa), str(pb), "--lang", "en"])
            self.assertEqual(rc, 0)
            self.assertIn("Run A vs Run B", buf.getvalue())
            self.assertIn("Cache Bust", buf.getvalue())


class TestHTTPServer(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_server(host="127.0.0.1", port=0, auto_shutdown=False)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _get(self, path: str) -> tuple[int, str]:
        with urlopen(self.base + path, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")

    def _post_json(self, path: str, body: dict) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8")
        req = Request(self.base + path, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_static_and_health_and_demo(self) -> None:
        st, html = self._get("/")
        self.assertEqual(st, 200)
        self.assertIn("trace-diff", html)

        st_h, health_raw = self._get("/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(health_raw)["status"], "ok")

        st_d, demo_raw = self._get("/api/demo")
        self.assertEqual(st_d, 200)
        demo = json.loads(demo_raw)
        self.assertEqual(demo["delta"]["divergence_step"], 9)

        st_s, sess_raw = self._get("/api/sessions?limit=5")
        self.assertEqual(st_s, 200)
        self.assertIn("sessions", json.loads(sess_raw))

    def test_upload_single_and_diff_and_error_cases(self) -> None:
        line_a = json.dumps({"tool": "fs.read", "target": "a.py", "cache_read": 90000, "input_new": 5000, "output": 500})
        line_b = json.dumps({"tool": "fs.read", "target": "a.py", "cache_read": 10000, "input_new": 85000, "output": 500})

        st1, res1 = self._post_json("/api/upload", {"name": "a.jsonl", "content": line_a})
        self.assertEqual(st1, 200)
        self.assertEqual(res1["mode"], "single")

        st2, res2 = self._post_json(
            "/api/upload",
            {
                "run_a": {"name": "a.jsonl", "content": line_a},
                "run_b": {"name": "b.jsonl", "content": line_a + "\n" + line_b},
            },
        )
        self.assertEqual(st2, 200)
        self.assertEqual(res2["mode"], "diff")
        self.assertEqual(res2["run_b"]["summary"]["anomaly_count"], 1)

        st_bad, err_res = self._post_json("/api/upload", {"name": "empty.jsonl", "content": "not json"})
        self.assertEqual(st_bad, 422)
        self.assertIn("error", err_res)

        st_hb, hb = self._post_json("/api/heartbeat", {})
        self.assertEqual(st_hb, 200)
        self.assertTrue(hb["ok"])

    def test_favicon_returns_204(self) -> None:
        with urlopen(self.base + "/favicon.ico", timeout=5) as resp:
            self.assertEqual(resp.status, 204)

    def test_p0_path_allowlist_blocks_arbitrary_files_and_existence_probing(self) -> None:
        # 1. System file outside allowlist (bad extension + outside root) -> 403
        st_win, body_win = self._post_json("/api/analyze", {"path": r"C:\Windows\win.ini"})
        self.assertEqual(st_win, 403)

        # 2. Existing .json file in arbitrary temp dir -> 403 (identical error body, no oracle)
        with tempfile.TemporaryDirectory() as tmp:
            existing_json = Path(tmp) / "secret.json"
            existing_json.write_text('{"steps":[]}', encoding="utf-8")
            st_exist, body_exist = self._post_json("/api/analyze", {"path": str(existing_json)})
            self.assertEqual(st_exist, 403)

            # 3. Nonexistent path outside allowlist -> identical 403 & body (no existence oracle)
            missing_json = Path(tmp) / "does_not_exist.jsonl"
            st_miss, body_miss = self._post_json("/api/analyze", {"path": str(missing_json)})
            self.assertEqual(st_miss, 403)
            self.assertEqual(body_win, body_exist)
            self.assertEqual(body_exist, body_miss)

            # 4. /api/diff with non-allowlisted path on run_a or run_b -> 403
            valid_content = json.dumps({"tool": "fs.read", "target": "a.py", "cache_read": 90000, "input_new": 5000, "output": 500})
            st_da, _ = self._post_json(
                "/api/diff",
                {"run_a": {"path": str(existing_json)}, "run_b": {"content": valid_content, "name": "b.jsonl"}},
            )
            self.assertEqual(st_da, 403)
            st_db, _ = self._post_json(
                "/api/diff",
                {"run_a": {"content": valid_content, "name": "a.jsonl"}, "run_b": {"path": str(existing_json)}},
            )
            self.assertEqual(st_db, 403)

            # 5. /api/upload forbids path field completely -> 400
            st_up1, _ = self._post_json("/api/upload", {"path": str(existing_json)})
            self.assertEqual(st_up1, 400)
            st_up2, _ = self._post_json(
                "/api/upload",
                {"run_a": {"path": str(existing_json)}, "run_b": {"content": valid_content, "name": "b.jsonl"}},
            )
            self.assertEqual(st_up2, 400)

    def test_allowlisted_root_titles_and_oversize_413(self) -> None:
        line_a = json.dumps({"tool": "fs.read", "target": "a.py", "cache_read": 90000, "input_new": 5000, "output": 500})
        line_b = json.dumps({"tool": "fs.read", "target": "b.py", "cache_read": 10000, "input_new": 85000, "output": 500})

        with tempfile.TemporaryDirectory() as tmp:
            allowed_dir = Path(tmp)
            srv = create_server(host="127.0.0.1", port=0, auto_shutdown=False, allowed_roots=[allowed_dir])
            port = srv.server_address[1]
            base = f"http://127.0.0.1:{port}"
            t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            t.start()
            try:
                def post(path: str, body: dict) -> tuple[int, dict]:
                    data = json.dumps(body).encode("utf-8")
                    req = Request(base + path, data=data, headers={"Content-Type": "application/json"}, method="POST")
                    try:
                        with urlopen(req, timeout=5) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except HTTPError as exc:
                        return exc.code, json.loads(exc.read().decode("utf-8"))

                pa = allowed_dir / "transcript_full.jsonl"
                pb = allowed_dir / "other.jsonl"
                pa.write_text(line_a + "\n", encoding="utf-8")
                pb.write_text(line_a + "\n" + line_b + "\n", encoding="utf-8")

                # Readable title passthrough on allowlisted files
                st_a, res_a = post("/api/analyze", {"path": str(pa), "title": "Auth Baseline Run"})
                self.assertEqual(st_a, 200)
                self.assertEqual(res_a["summary"]["title"], "Auth Baseline Run")

                st_d, res_d = post(
                    "/api/diff",
                    {
                        "run_a": {"path": str(pa), "title": "Baseline Auth"},
                        "run_b": {"path": str(pb), "title": "Regression Auth"},
                    },
                )
                self.assertEqual(st_d, 200)
                self.assertEqual(res_d["run_a"]["summary"]["title"], "Baseline Auth")
                self.assertEqual(res_d["run_b"]["summary"]["title"], "Regression Auth")

                # Disallowed extension inside allowlisted dir -> 403
                bad_ext = allowed_dir / "notes.txt"
                bad_ext.write_text("hello", encoding="utf-8")
                st_ext, _ = post("/api/analyze", {"path": str(bad_ext)})
                self.assertEqual(st_ext, 403)

                # Missing .jsonl inside allowlisted dir -> 404
                st_404, _ = post("/api/analyze", {"path": str(allowed_dir / "missing.jsonl")})
                self.assertEqual(st_404, 404)

                # Oversize (> 25 MB) file inside allowlisted dir -> 413
                big_file = allowed_dir / "oversize.jsonl"
                with big_file.open("wb") as fh:
                    fh.seek(25 * 1024 * 1024 + 1024)
                    fh.write(b"\n")
                st_413, _ = post("/api/analyze", {"path": str(big_file)})
                self.assertEqual(st_413, 413)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_path_traversal_blocked(self) -> None:
        try:
            urlopen(self.base + "/../__init__.py", timeout=5)
            self.fail("Expected HTTP error for path traversal")
        except HTTPError as exc:
            self.assertIn(exc.code, (403, 404))


if __name__ == "__main__":
    unittest.main()
