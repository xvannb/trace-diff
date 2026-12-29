"""Strictly read-only local session discovery, metadata lookup, and built-in sample loader.

All external SQLite databases are opened in strictly read-only URI mode
(`mode=ro&immutable=1` with fallback `mode=ro`), never modifying external files.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
ORCA_TAG_RE = re.compile(r"^\[Orca:[^\]]*\]\s*", re.IGNORECASE)
XML_BLOCK_RE = re.compile(
    r"<(?:system-reminder|command-name|command-message|command-args|local-command-[a-z-]+|environment_context|instructions|ADDITIONAL_METADATA)[^>]*>.*?</(?:system-reminder|command-name|command-message|command-args|local-command-[a-z-]+|environment_context|instructions|ADDITIONAL_METADATA)>",
    re.DOTALL | re.IGNORECASE,
)
SKIP_LINE_PREFIXES = (
    "you are working inside orca",
    "your coordinator",
    "your task id",
    "your orca session id",
    "configured model=",
    "the coordinator cannot see",
    "=== cli commands ===",
    "=== after you send",
    "=== sub-dispatch ===",
    "from:",
    "to:",
    "date:",
)
IGNORED_PROJECT_NAMES = {"chat-scratch", "tmp", "temp", "system32", "windows", ""}


def resource_path(relative: str) -> Path:
    """Resolve package resource path for both source checkout and PyInstaller onefile."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "trace_diff" / relative
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / relative


def load_demo_texts() -> Tuple[str, str]:
    """Load built-in synthetic desensitized demo A and B traces."""
    samples_dir = resource_path("samples")
    text_a = (samples_dir / "demo_run_a.json").read_text(encoding="utf-8")
    text_b = (samples_dir / "demo_run_b.json").read_text(encoding="utf-8")
    return text_a, text_b


def _orca_appdata_dir() -> Optional[Path]:
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "orca"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "orca"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg:
            return Path(xdg) / "orca"
        return Path.home() / ".config" / "orca"
    return None


def _open_sqlite_readonly(db_path: Path) -> Optional[sqlite3.Connection]:
    """Open an existing SQLite file strictly read-only without creating WAL/lock files."""
    if not db_path.exists() or not db_path.is_file():
        return None
    try:
        base_uri = db_path.resolve().as_uri()
    except OSError:
        return None

    for suffix in ("?mode=ro&immutable=1", "?mode=ro"):
        try:
            return sqlite3.connect(base_uri + suffix, uri=True, timeout=0.5)
        except sqlite3.Error:
            continue
    return None


def _truncate_title(text: str, max_len: int = 72) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def clean_session_title(raw: str, max_len: int = 72) -> str:
    """Strip Orca/agent system wrappers and extract a clean human-readable title."""
    if not raw or not isinstance(raw, str):
        return ""

    text = XML_BLOCK_RE.sub(" ", raw)
    text = text.replace("<USER_REQUEST>", "\n").replace("</USER_REQUEST>", "\n")

    # Prefer explicit Subject: header if present in mail/dispatch payloads
    subj_match = re.search(r"(?im)^\s*Subject\s*:\s*(.+)$", text)
    if subj_match:
        cand = ORCA_TAG_RE.sub("", subj_match.group(1).strip()).strip()
        if cand:
            return _truncate_title(cand, max_len=max_len)

    # Prefer content inside === TASK === section if present
    task_idx = text.find("=== TASK ===")
    if task_idx != -1:
        text = text[task_idx + len("=== TASK ===") :]

    lines = [ln.strip() for ln in text.splitlines()]
    for line in lines:
        if not line:
            continue
        # Strip box-drawing / divider lines like "──── From: ..." or "---"
        if set(line) <= set("-=_─━—*# "):
            continue
        if line.startswith(("────", "───", "━━━")):
            # If inline text follows "──── From: ... ────", skip header line
            continue
        cleaned = ORCA_TAG_RE.sub("", line).strip()
        cleaned = re.sub(r"^#+\s*", "", cleaned).strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if any(low.startswith(pref) for pref in SKIP_LINE_PREFIXES):
            continue
        if cleaned.startswith("```") or cleaned.startswith("<"):
            continue
        return _truncate_title(cleaned, max_len=max_len)

    return ""


def _extract_project_from_path(raw_path: str) -> str:
    if not raw_path:
        return ""
    norm = raw_path.strip().rstrip("/\\")
    if not norm:
        return ""
    # Split on both Windows and POSIX separators
    parts = [p for p in re.split(r"[/\\]+", norm) if p and not re.fullmatch(r"[A-Za-z]:", p)]
    for part in reversed(parts):
        low = part.lower()
        if low in IGNORED_PROJECT_NAMES:
            continue
        # Skip 32-char hex scratch hashes
        if re.fullmatch(r"[0-9a-f]{24,}", low):
            continue
        return part
    return ""


def _extract_project_from_workspace_uris(raw_uris: str) -> str:
    if not raw_uris:
        return ""
    candidates: List[str] = []
    stripped = raw_uris.strip()
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                candidates = [str(x) for x in parsed if x]
        except json.JSONDecodeError:
            candidates = [stripped]
    else:
        candidates = [stripped]

    fallback = ""
    for uri in candidates:
        path_str = uri
        if uri.lower().startswith("file://"):
            u = urlparse(uri)
            path_str = unquote(u.path)
            if path_str.startswith("/") and len(path_str) > 2 and path_str[2] == ":":
                path_str = path_str[1:]
        lower_path = path_str.lower()
        name = _extract_project_from_path(path_str)
        if not name:
            continue
        if "chat-scratch" in lower_path:
            if not fallback:
                fallback = name
            continue
        return name
    return fallback


def _extract_project_from_claude_dir(dir_name: str) -> str:
    if not dir_name:
        return ""
    # Claude encodes paths like "F--trace-diff" or "C--Users-name-projects-app"
    decoded = dir_name.replace("--", "/")
    parts = [p for p in decoded.split("/") if p]
    if len(parts) >= 2 and len(parts[0]) == 1 and parts[0].isalpha():
        parts = parts[1:]
    for part in reversed(parts):
        low = part.lower()
        if low in IGNORED_PROJECT_NAMES or low.startswith("users-"):
            continue
        return part
    return ""


def _format_short_time(mtime: float) -> str:
    try:
        dt = datetime.fromtimestamp(mtime).astimezone()
        return dt.strftime("%m-%d %H:%M")
    except (OSError, ValueError):
        return ""


def _load_antigravity_db_metadata(db_path: Path) -> Dict[str, Dict[str, str]]:
    """Read conversation_id -> {title, project} from conversation_summaries.db (strictly RO)."""
    meta: Dict[str, Dict[str, str]] = {}
    con = _open_sqlite_readonly(db_path)
    if con is None:
        return meta
    try:
        cur = con.execute(
            "SELECT conversation_id, title, preview, workspace_uris FROM conversation_summaries"
        )
        for cid, title, preview, workspace_uris in cur.fetchall():
            if not cid:
                continue
            clean_t = clean_session_title(str(title or "")) or clean_session_title(str(preview or ""))
            proj = _extract_project_from_workspace_uris(str(workspace_uris or ""))
            meta[str(cid)] = {"title": clean_t, "project": proj}
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return meta


def _load_codex_db_metadata(codex_root: Path) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]:
    """Read Codex state_*.sqlite threads table (strictly RO).

    Returns (by_id, by_norm_path).
    """
    by_id: Dict[str, Dict[str, str]] = {}
    by_path: Dict[str, Dict[str, str]] = {}
    if not codex_root.exists() or not codex_root.is_dir():
        return by_id, by_path

    db_files = sorted(codex_root.glob("state_*.sqlite"), reverse=True)
    for db_path in db_files:
        con = _open_sqlite_readonly(db_path)
        if con is None:
            continue
        try:
            cols = {
                row[1]
                for row in con.execute("PRAGMA table_info(threads)").fetchall()
            }
            if "id" not in cols:
                continue
            sel_cols = ["id"]
            for opt in ("rollout_path", "cwd", "title", "first_user_message", "preview"):
                sel_cols.append(opt if opt in cols else "'' AS " + opt)
            sql = f"SELECT {', '.join(sel_cols)} FROM threads"
            for row in con.execute(sql).fetchall():
                tid, rollout_path, cwd, title, first_msg, preview = row
                clean_t = (
                    clean_session_title(str(title or ""))
                    or clean_session_title(str(first_msg or ""))
                    or clean_session_title(str(preview or ""))
                )
                proj = _extract_project_from_path(str(cwd or ""))
                info = {"id": str(tid or ""), "title": clean_t, "project": proj}
                if tid and str(tid) not in by_id:
                    by_id[str(tid)] = info
                if rollout_path:
                    norm_p = os.path.normcase(os.path.normpath(str(rollout_path)))
                    if norm_p not in by_path:
                        by_path[norm_p] = info
        except sqlite3.Error:
            pass
        finally:
            con.close()
    return by_id, by_path


def _read_head_lines(file_path: Path, max_bytes: int = 65536, max_lines: int = 45) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    try:
        with file_path.open("r", encoding="utf-8", errors="replace") as fh:
            chunk = fh.read(max_bytes)
    except OSError:
        return records
    for line in chunk.splitlines()[:max_lines]:
        s = line.strip()
        if not s or not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    return records


def _extract_fallback_antigravity(file_path: Path) -> Tuple[str, str]:
    title = ""
    project = ""
    for rec in _read_head_lines(file_path):
        rtype = str(rec.get("type", "")).upper()
        if rtype == "USER_INPUT" or rec.get("role") == "user":
            content = rec.get("content")
            if isinstance(content, str):
                title = clean_session_title(content)
            elif isinstance(content, list):
                joined = " ".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
                title = clean_session_title(joined)
            if title:
                break
        if not project and rec.get("cwd"):
            project = _extract_project_from_path(str(rec["cwd"]))
    return title, project


def _extract_fallback_codex(file_path: Path) -> Tuple[str, str, str]:
    """Return (session_id, title, project) from Codex JSONL head."""
    session_id = ""
    title = ""
    project = ""
    for rec in _read_head_lines(file_path):
        rtype = str(rec.get("type", ""))
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        if rtype == "session_meta":
            if payload.get("id") and not session_id:
                session_id = str(payload["id"])
            if payload.get("cwd") and not project:
                project = _extract_project_from_path(str(payload["cwd"]))
        elif rtype == "event_msg" and payload.get("type") == "user_message" and not title:
            title = clean_session_title(str(payload.get("message") or payload.get("text") or ""))
        elif rtype == "response_item" and payload.get("role") == "user" and not title:
            content = payload.get("content")
            if isinstance(content, list):
                texts = [str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") in ("input_text", "text")]
                title = clean_session_title("\n".join(texts))
            elif isinstance(content, str):
                title = clean_session_title(content)
        if session_id and title and project:
            break
    return session_id, title, project


def _extract_claude_meta(file_path: Path) -> Tuple[str, str, str]:
    """Return (session_id, title, project) from Claude Code JSONL head."""
    session_id = ""
    summary_title = ""
    first_user_title = ""
    project = ""
    for rec in _read_head_lines(file_path, max_bytes=98304, max_lines=60):
        if rec.get("sessionId") and not session_id:
            session_id = str(rec["sessionId"])
        if rec.get("cwd") and not project:
            project = _extract_project_from_path(str(rec["cwd"]))
        rtype = str(rec.get("type", ""))
        if rtype == "summary" and not summary_title:
            summary_title = clean_session_title(str(rec.get("summary") or ""))
        elif rtype == "user" and not rec.get("isMeta") and not first_user_title:
            msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
            content = msg.get("content")
            if isinstance(content, str):
                first_user_title = clean_session_title(content)
            elif isinstance(content, list):
                texts = [
                    str(b.get("text", ""))
                    for b in content
                    if isinstance(b, dict) and b.get("type") == "text"
                ]
                first_user_title = clean_session_title("\n".join(texts))
        if summary_title and project and session_id:
            break

    if not project:
        project = _extract_project_from_claude_dir(file_path.parent.name)
    return session_id or file_path.stem, summary_title or first_user_title, project


def _antigravity_conv_id_and_rank(file_path: Path) -> Tuple[str, int]:
    """Extract conversationId and quality rank (transcript_full > transcript > other)."""
    parts = file_path.parts
    conv_id = ""
    for idx, part in enumerate(parts):
        if part.lower() == "brain" and idx + 1 < len(parts):
            conv_id = parts[idx + 1]
            break
    if not conv_id:
        m = UUID_RE.search(str(file_path))
        conv_id = m.group(0) if m else file_path.stem

    lname = file_path.name.lower()
    if lname == "transcript_full.jsonl":
        rank = 3
    elif lname == "transcript.jsonl":
        rank = 2
    else:
        rank = 1
    return conv_id, rank


def _codex_id_from_path(file_path: Path) -> str:
    m = UUID_RE.search(file_path.stem)
    return m.group(0) if m else file_path.stem


def _walk_bounded(
    root: Path,
    extensions: Tuple[str, ...],
    skip_dirs: Tuple[str, ...] = (),
    max_depth: int = 6,
    max_files_scanned: int = 800,
) -> List[Path]:
    found: List[Path] = []
    if not root.exists() or not root.is_dir():
        return found

    skip_lower = {d.lower() for d in skip_dirs}
    stack: List[Tuple[Path, int]] = [(root, 0)]
    scanned = 0
    while stack and scanned < max_files_scanned:
        current, depth = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    scanned += 1
                    if scanned > max_files_scanned:
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() in skip_lower:
                                continue
                            if depth < max_depth:
                                stack.append((Path(entry.path), depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            lname = entry.name.lower()
                            if any(lname.endswith(ext) for ext in extensions):
                                if entry.stat().st_size > 0:
                                    found.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def allowed_session_roots() -> List[Path]:
    """Return the controlled allowlist of local agent session root directories."""
    home = Path.home()
    roots: List[Path] = [
        home / ".codex" / "sessions",
        home / ".claude" / "projects",
        home / ".gemini" / "antigravity" / "brain",
    ]
    orca = _orca_appdata_dir()
    if orca:
        roots.append(orca / "codex-runtime-home" / "home" / "sessions")
        roots.append(orca / "agy-sessions")
    return roots


def _default_source_specs() -> List[Tuple[str, Path, Tuple[str, ...]]]:
    home = Path.home()
    specs: List[Tuple[str, Path, Tuple[str, ...]]] = [
        ("codex", home / ".codex" / "sessions", (".jsonl",)),
        ("claude_code", home / ".claude" / "projects", (".jsonl",)),
        ("antigravity", home / ".gemini" / "antigravity" / "brain", (".jsonl",)),
    ]
    orca = _orca_appdata_dir()
    if orca and orca.exists():
        codex_orca = orca / "codex-runtime-home" / "home" / "sessions"
        if codex_orca.exists():
            specs.append(("codex", codex_orca, (".jsonl",)))
        agy_sessions = orca / "agy-sessions"
        if agy_sessions.exists():
            try:
                children = []
                for child in agy_sessions.iterdir():
                    brain = child / "brain"
                    if brain.exists() and brain.is_dir():
                        try:
                            children.append((brain.stat().st_mtime, brain))
                        except OSError:
                            continue
                children.sort(key=lambda x: x[0], reverse=True)
                for _mt, brain in children[:30]:
                    specs.append(("antigravity", brain, (".jsonl",)))
            except OSError:
                pass
    return specs


def discover_local_sessions(
    limit: int = 24,
    extra_roots: Optional[List[Tuple[str, Path, Tuple[str, ...]]]] = None,
) -> List[Dict[str, Any]]:
    """Read-only scan of local agent log directories with real titles and deduplication.

    Never creates, modifies, or writes any file or database.
    Silently skips missing or permission-denied directories.
    """
    specs = extra_roots if extra_roots is not None else _default_source_specs()

    # Lazily cached read-only SQLite metadata indices per root parent
    agy_db_cache: Dict[Path, Dict[str, Dict[str, str]]] = {}
    codex_db_cache: Dict[Path, Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]] = {}

    def get_agy_meta(parent: Path) -> Dict[str, Dict[str, str]]:
        if parent not in agy_db_cache:
            db_path = parent / "conversation_summaries.db"
            agy_db_cache[parent] = _load_antigravity_db_metadata(db_path) if db_path.exists() else {}
        return agy_db_cache[parent]

    def get_codex_meta(parent: Path) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]:
        if parent not in codex_db_cache:
            codex_db_cache[parent] = _load_codex_db_metadata(parent)
        return codex_db_cache[parent]

    # Collect & deduplicate best file per (source, session_id)
    # Value tuple: (rank, size_bytes, mtime, file_path, root, source, session_id)
    best_by_key: Dict[Tuple[str, str], Tuple[int, int, float, Path, Path, str, str]] = {}

    for source, root, exts in specs:
        skip_dirs = ("chunks", "steps", "scratch", "media", "artifacts") if source == "antigravity" else ()
        for file_path in _walk_bounded(root, exts, skip_dirs=skip_dirs):
            try:
                st = file_path.stat()
            except OSError:
                continue

            if source == "antigravity":
                if any(p.lower() == "chunks" for p in file_path.parts):
                    continue
                session_id, rank = _antigravity_conv_id_and_rank(file_path)
            elif source == "codex":
                session_id = _codex_id_from_path(file_path)
                rank = 2
            else:
                session_id = file_path.stem
                rank = 2

            dedup_key = (source, session_id)
            candidate = (rank, st.st_size, st.st_mtime, file_path, root, source, session_id)
            existing = best_by_key.get(dedup_key)
            if existing is None or (candidate[0], candidate[1], candidate[2]) > (existing[0], existing[1], existing[2]):
                best_by_key[dedup_key] = candidate

    # Sort deduplicated candidates by mtime desc before enriching titles (fast!)
    sorted_candidates = sorted(best_by_key.values(), key=lambda x: x[2], reverse=True)

    results: List[Dict[str, Any]] = []
    # Keep track of Claude sessionId dedup if two files share the same internal sessionId
    seen_resolved_keys: set[Tuple[str, str]] = set()

    for _rank, size_bytes, mtime, file_path, root, source, session_id in sorted_candidates:
        if len(results) >= limit:
            break

        title = ""
        project = ""
        resolved_id = session_id

        if source == "antigravity":
            db_info = get_agy_meta(root.parent).get(session_id, {})
            title = db_info.get("title", "")
            project = db_info.get("project", "")
            if not title or not project:
                fb_title, fb_proj = _extract_fallback_antigravity(file_path)
                title = title or fb_title
                project = project or fb_proj
            if not title:
                title = f"Antigravity {session_id[:8]}"
        elif source == "codex":
            by_id, by_path = get_codex_meta(root.parent)
            norm_p = os.path.normcase(os.path.normpath(str(file_path)))
            db_info = by_path.get(norm_p) or by_id.get(session_id) or {}
            title = db_info.get("title", "")
            project = db_info.get("project", "")
            if not title or not project:
                fb_id, fb_title, fb_proj = _extract_fallback_codex(file_path)
                if fb_id:
                    resolved_id = fb_id
                    if not title and fb_id in by_id:
                        title = by_id[fb_id].get("title", "")
                        project = project or by_id[fb_id].get("project", "")
                title = title or fb_title
                project = project or fb_proj
            if not title:
                title = f"Codex {resolved_id[:8]}"
        else:
            cl_id, cl_title, cl_proj = _extract_claude_meta(file_path)
            resolved_id = cl_id or session_id
            title = cl_title or f"Claude {resolved_id[:8]}"
            project = cl_proj

        final_key = (source, resolved_id)
        if final_key in seen_resolved_keys:
            continue
        seen_resolved_keys.add(final_key)

        try:
            rel_path = str(file_path.relative_to(root)).replace("\\", "/")
        except ValueError:
            rel_path = file_path.name

        modified_iso = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
        results.append(
            {
                "id": resolved_id,
                "source": source,
                "title": title,
                "project": project,
                "time_short": _format_short_time(mtime),
                "modified": modified_iso,
                "relative_path": rel_path,
                "name": file_path.name,
                "display_name": title,
                "path": str(file_path),
                "size_bytes": size_bytes,
            }
        )

    return results


def resolve_session_title(file_path: Path) -> str:
    """Resolve a human-readable session title for a local trace file path (strictly RO)."""
    try:
        resolved = file_path.resolve()
    except OSError:
        return file_path.name

    parts_lower = [p.lower() for p in resolved.parts]

    # Antigravity layout: .../<root>/brain/<conv_id>/...
    if "brain" in parts_lower:
        b_idx = parts_lower.index("brain")
        if b_idx + 1 < len(resolved.parts):
            conv_id = resolved.parts[b_idx + 1]
            db_path = Path(*resolved.parts[:b_idx]) / "conversation_summaries.db"
            if db_path.exists():
                meta = _load_antigravity_db_metadata(db_path)
                if conv_id in meta and meta[conv_id].get("title"):
                    return meta[conv_id]["title"]
            fb_title, _ = _extract_fallback_antigravity(resolved)
            if fb_title:
                return fb_title

    # Codex layout: .../<codex_root>/sessions/...
    if "sessions" in parts_lower:
        s_idx = parts_lower.index("sessions")
        codex_root = Path(*resolved.parts[:s_idx])
        by_id, by_path = _load_codex_db_metadata(codex_root)
        norm_p = os.path.normcase(os.path.normpath(str(resolved)))
        cid = _codex_id_from_path(resolved)
        info = by_path.get(norm_p) or by_id.get(cid)
        if info and info.get("title"):
            return info["title"]
        _, fb_title, _ = _extract_fallback_codex(resolved)
        if fb_title:
            return fb_title

    # Claude Code layout: .../.claude/projects/...
    if ".claude" in parts_lower and "projects" in parts_lower:
        _, cl_title, _ = _extract_claude_meta(resolved)
        if cl_title:
            return cl_title

    return file_path.name
