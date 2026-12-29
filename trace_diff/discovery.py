"""Strictly read-only local session discovery and built-in sample loader."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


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


def _candidate_roots() -> List[Tuple[str, Path, Tuple[str, ...]]]:
    home = Path.home()
    roots: List[Tuple[str, Path, Tuple[str, ...]]] = [
        ("codex", home / ".codex" / "sessions", (".jsonl",)),
        ("claude_code", home / ".claude" / "projects", (".jsonl",)),
        ("antigravity", home / ".gemini" / "antigravity" / "brain", (".jsonl",)),
    ]
    return roots


def _walk_bounded(
    root: Path,
    extensions: Tuple[str, ...],
    max_depth: int = 5,
    max_files_scanned: int = 400,
) -> List[Path]:
    found: List[Path] = []
    if not root.exists() or not root.is_dir():
        return found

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


def discover_local_sessions(
    limit: int = 20,
    extra_roots: Optional[List[Tuple[str, Path, Tuple[str, ...]]]] = None,
) -> List[Dict[str, Any]]:
    """Read-only scan of standard local agent log directories.

    Never creates, modifies, or writes any file or directory.
    Silently skips missing or permission-denied directories.
    """
    roots = extra_roots if extra_roots is not None else _candidate_roots()
    entries: List[Tuple[float, Dict[str, Any]]] = []

    for source, root, exts in roots:
        for file_path in _walk_bounded(root, exts):
            try:
                st = file_path.stat()
            except OSError:
                continue
            mtime = st.st_mtime
            modified_iso = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
            # Display short parent/name context without exposing full home prefix in UI label
            parent_label = file_path.parent.name
            display_name = f"{parent_label}/{file_path.name}" if parent_label else file_path.name
            entries.append(
                (
                    mtime,
                    {
                        "source": source,
                        "name": file_path.name,
                        "display_name": display_name,
                        "path": str(file_path),
                        "size_bytes": st.st_size,
                        "modified": modified_iso,
                    },
                )
            )

    entries.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in entries[:limit]]
