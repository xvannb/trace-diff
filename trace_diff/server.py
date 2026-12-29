"""Local HTTP server for trace-diff desktop app and interactive web UI."""

from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import __version__
from .analyzer import analyze_steps
from .diff import diff_sessions
from .discovery import (
    allowed_session_roots,
    discover_local_sessions,
    load_demo_texts,
    resolve_session_title,
    resource_path,
)
from .parsers import FileTooLargeError, parse_trace_file, parse_trace_text

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety limit
ALLOWED_TRACE_EXTENSIONS = (".jsonl", ".json")


class AccessForbiddenError(Exception):
    """Raised when a requested path violates the allowlist or extension policy."""


class PayloadTooLargeError(Exception):
    """Raised when a request payload or local trace file exceeds MAX_UPLOAD_BYTES."""


def build_demo_diff() -> Dict[str, Any]:
    text_a, text_b = load_demo_texts()
    steps_a, fmt_a, warn_a = parse_trace_text(text_a, file_name="baseline_fix_auth.jsonl")
    steps_b, fmt_b, warn_b = parse_trace_text(text_b, file_name="regression_fix_auth.jsonl")
    rep_a = analyze_steps(steps_a, file_name="baseline_fix_auth.jsonl", source_format=fmt_a, label="Run A", warnings=warn_a)
    rep_b = analyze_steps(steps_b, file_name="regression_fix_auth.jsonl", source_format=fmt_b, label="Run B", warnings=warn_b)
    return diff_sessions(rep_a, rep_b).to_dict()


class TraceDiffServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        auto_shutdown: bool = False,
        idle_timeout_sec: float = 18.0,
        shutdown_grace_sec: float = 2.5,
        allowed_roots: Optional[List[Path]] = None,
    ) -> None:
        self.web_dir: Path = resource_path("web")
        self.allowed_roots: Optional[List[Path]] = list(allowed_roots) if allowed_roots is not None else None
        self.auto_shutdown = auto_shutdown
        self.idle_timeout_sec = idle_timeout_sec
        self.shutdown_grace_sec = shutdown_grace_sec
        self.started_at = time.monotonic()
        self.last_heartbeat = time.monotonic()
        self.client_seen = False
        self._shutdown_requested_at: Optional[float] = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        super().__init__(server_address, TraceDiffHandler)

    def get_allowed_roots(self) -> List[Path]:
        if self.allowed_roots is not None:
            return self.allowed_roots
        return allowed_session_roots()

    def note_activity(self) -> None:
        with self._lock:
            self.client_seen = True
            self.last_heartbeat = time.monotonic()
            # Cancel pending pagehide grace shutdown if client reloaded
            self._shutdown_requested_at = None

    def request_shutdown(self, immediate: bool = False) -> None:
        with self._lock:
            if immediate:
                self._stop_event.set()
                threading.Thread(target=self.shutdown, daemon=True).start()
            else:
                self._shutdown_requested_at = time.monotonic()

    def should_exit(self) -> bool:
        if self._stop_event.is_set():
            return True
        if not self.auto_shutdown:
            return False
        now = time.monotonic()
        with self._lock:
            if (
                self._shutdown_requested_at is not None
                and (now - self._shutdown_requested_at) >= self.shutdown_grace_sec
            ):
                return True
            if self.client_seen and (now - self.last_heartbeat) >= self.idle_timeout_sec:
                return True
            # If browser never connected within 60s, exit cleanly
            if not self.client_seen and (now - self.started_at) >= 60.0:
                return True
        return False


class TraceDiffHandler(BaseHTTPRequestHandler):
    server: TraceDiffServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Silence verbose HTTP logs in desktop/CLI mode
        return

    def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json_body(self) -> Dict[str, Any]:
        length_str = self.headers.get("Content-Length", "0")
        try:
            length = int(length_str)
        except ValueError:
            raise ValueError("Invalid Content-Length")
        if length < 0:
            raise ValueError("Invalid Content-Length")
        if length > MAX_UPLOAD_BYTES:
            raise PayloadTooLargeError("Payload exceeds 25 MB limit")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object body")
        return data

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
        # Prevent path traversal
        try:
            base = self.server.web_dir.resolve()
            target = (base / rel).resolve()
            target.relative_to(base)
        except (ValueError, OSError):
            self._send_error_json("Forbidden", HTTPStatus.FORBIDDEN)
            return

        if not target.exists() or not target.is_file():
            self._send_error_json("Not found", HTTPStatus.NOT_FOUND)
            return

        data = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _resolve_allowed_session_path(self, raw_path: Any) -> Path:
        """Strictly validate a local trace path BEFORE any existence/stat probe.

        1. Canonicalize with resolve(strict=False) without probing existence.
        2. Enforce .jsonl / .json suffix and membership in allowlisted session roots.
           Any violation raises AccessForbiddenError uniformly (HTTP 403), preventing
           existence probing of arbitrary local files.
        3. Only after passing allowlist + suffix checks, verify file existence,
           re-check resolved symlink target against allowlist, and enforce MAX_UPLOAD_BYTES.
        """
        if not isinstance(raw_path, str) or not raw_path.strip() or "\x00" in raw_path:
            raise AccessForbiddenError("Access denied")

        try:
            candidate = Path(raw_path).resolve(strict=False)
        except (OSError, ValueError):
            raise AccessForbiddenError("Access denied")

        if candidate.suffix.lower() not in ALLOWED_TRACE_EXTENSIONS:
            raise AccessForbiddenError("Access denied")

        resolved_roots: List[Path] = []
        for root in self.server.get_allowed_roots():
            try:
                resolved_roots.append(root.resolve(strict=False))
            except (OSError, ValueError):
                continue

        if not any(candidate.is_relative_to(root) for root in resolved_roots):
            raise AccessForbiddenError("Access denied")

        # Only probe filesystem existence after passing suffix and allowlist checks
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError("Session file not found")

        # Re-verify canonical real target against allowlist & suffix (prevents symlink escapes)
        try:
            real_path = candidate.resolve(strict=True)
        except OSError:
            raise FileNotFoundError("Session file not found")

        if real_path.suffix.lower() not in ALLOWED_TRACE_EXTENSIONS:
            raise AccessForbiddenError("Access denied")
        if not any(real_path.is_relative_to(root) for root in resolved_roots):
            raise AccessForbiddenError("Access denied")

        try:
            size_bytes = real_path.stat().st_size
        except OSError:
            raise FileNotFoundError("Session file not found")

        if size_bytes > MAX_UPLOAD_BYTES:
            raise PayloadTooLargeError("File exceeds 25 MB limit")

        return real_path

    def _analyze_source(self, item: Dict[str, Any], label: str, allow_path: bool = True) -> Any:
        explicit_title = str(item.get("title") or "").strip()
        if "path" in item and item.get("path") is not None:
            if not allow_path:
                raise ValueError("The 'path' field is not permitted on this endpoint")
            allowed_path = self._resolve_allowed_session_path(item["path"])
            try:
                steps, fmt, warnings = parse_trace_file(allowed_path, max_bytes=MAX_UPLOAD_BYTES)
            except FileTooLargeError as exc:
                raise PayloadTooLargeError(str(exc)) from exc
            title = explicit_title or resolve_session_title(allowed_path)
            return analyze_steps(steps, file_name=allowed_path.name, source_format=fmt, label=label, warnings=warnings, title=title)
        if "content" in item:
            name = str(item.get("name") or item.get("filename") or f"{label.lower().replace(' ', '_')}.jsonl")
            steps, fmt, warnings = parse_trace_text(str(item["content"]), file_name=name)
            return analyze_steps(steps, file_name=name, source_format=fmt, label=label, warnings=warnings, title=explicit_title or name)
        raise ValueError("Expected 'path' or 'content'" if allow_path else "Expected 'content'")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/health":
            self._send_json({"status": "ok", "version": __version__, "pid": os.getpid()})
            return
        if path == "/api/demo":
            self.server.note_activity()
            self._send_json(build_demo_diff())
            return
        if path == "/api/sessions":
            self.server.note_activity()
            qs = parse_qs(parsed.query)
            try:
                limit = max(1, min(50, int(qs.get("limit", ["20"])[0])))
            except ValueError:
                limit = 20
            sessions = discover_local_sessions(limit=limit)
            self._send_json({"sessions": sessions})
            return

        if path == "/" or not path.startswith("/api/"):
            if path == "/":
                self.server.note_activity()
            self._serve_static(path)
            return

        self._send_error_json("Unknown endpoint", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/heartbeat":
            self.server.note_activity()
            self._send_json({"ok": True})
            return

        if path == "/api/shutdown":
            immediate = qs.get("immediate", ["0"])[0] in ("1", "true", "yes")
            self._send_json({"ok": True, "immediate": immediate})
            self.server.request_shutdown(immediate=immediate)
            return

        try:
            body = self._read_json_body()
        except PayloadTooLargeError as exc:
            self._send_error_json(str(exc), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return
        except json.JSONDecodeError:
            self._send_error_json("Malformed JSON body", HTTPStatus.BAD_REQUEST)
            return

        self.server.note_activity()

        if path == "/api/analyze":
            try:
                report = self._analyze_source(body, label="Run", allow_path=True)
                if not report.steps:
                    self._send_error_json("No valid trace steps found in input", HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
                self._send_json(report.to_dict())
            except AccessForbiddenError as exc:
                self._send_error_json(str(exc), HTTPStatus.FORBIDDEN)
            except PayloadTooLargeError as exc:
                self._send_error_json(str(exc), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            except FileNotFoundError as exc:
                self._send_error_json(str(exc), HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/diff":
            try:
                src_a = (
                    body.get("run_a")
                    if isinstance(body.get("run_a"), dict)
                    else {"path": body.get("path_a"), "content": body.get("content_a"), "name": body.get("name_a"), "title": body.get("title_a")}
                )
                src_b = (
                    body.get("run_b")
                    if isinstance(body.get("run_b"), dict)
                    else {"path": body.get("path_b"), "content": body.get("content_b"), "name": body.get("name_b"), "title": body.get("title_b")}
                )
                src_a = {k: v for k, v in src_a.items() if v is not None}
                src_b = {k: v for k, v in src_b.items() if v is not None}
                rep_a = self._analyze_source(src_a, label="Run A", allow_path=True)
                rep_b = self._analyze_source(src_b, label="Run B", allow_path=True)
                if not rep_a.steps or not rep_b.steps:
                    self._send_error_json("One or both traces contained no valid steps", HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
                self._send_json(diff_sessions(rep_a, rep_b).to_dict())
            except AccessForbiddenError as exc:
                self._send_error_json(str(exc), HTTPStatus.FORBIDDEN)
            except PayloadTooLargeError as exc:
                self._send_error_json(str(exc), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            except FileNotFoundError as exc:
                self._send_error_json(str(exc), HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/upload":
            try:
                if "path" in body or "path_a" in body or "path_b" in body:
                    raise ValueError("The 'path' field is not permitted on /api/upload")
                run_a_raw = body.get("run_a")
                run_b_raw = body.get("run_b")
                if isinstance(run_a_raw, dict) and isinstance(run_b_raw, dict):
                    rep_a = self._analyze_source(run_a_raw, label="Run A", allow_path=False)
                    rep_b = self._analyze_source(run_b_raw, label="Run B", allow_path=False)
                    if not rep_a.steps or not rep_b.steps:
                        self._send_error_json("One or both uploaded files contained no valid steps", HTTPStatus.UNPROCESSABLE_ENTITY)
                        return
                    self._send_json(diff_sessions(rep_a, rep_b).to_dict())
                    return
                single_src = run_b_raw if isinstance(run_b_raw, dict) else (run_a_raw if isinstance(run_a_raw, dict) else body)
                rep = self._analyze_source(single_src, label="Run", allow_path=False)
                if not rep.steps:
                    self._send_error_json("Uploaded trace contained no valid steps", HTTPStatus.UNPROCESSABLE_ENTITY)
                    return
                self._send_json(rep.to_dict())
            except PayloadTooLargeError as exc:
                self._send_error_json(str(exc), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        self._send_error_json("Unknown endpoint", HTTPStatus.NOT_FOUND)


def create_server(
    host: str = "127.0.0.1",
    port: int = 0,
    auto_shutdown: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> TraceDiffServer:
    return TraceDiffServer((host, port), auto_shutdown=auto_shutdown, allowed_roots=allowed_roots)
