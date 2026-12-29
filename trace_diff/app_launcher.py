"""Desktop standalone window launcher for trace-diff."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

from .server import create_server


def _find_chromium_binary() -> Optional[str]:
    candidates = []
    if sys.platform.startswith("win"):
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates.extend(
            [
                Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
                Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe",
            ]
        )
        if local_app:
            candidates.append(Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe")
        for cmd in ("msedge", "chrome"):
            hit = shutil.which(cmd)
            if hit:
                candidates.append(Path(hit))
    elif sys.platform == "darwin":
        candidates.extend(
            [
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ]
        )
    else:
        for cmd in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
            hit = shutil.which(cmd)
            if hit:
                candidates.append(Path(hit))

    for path in candidates:
        if path.exists():
            return str(path)
    return None


def launch_app(
    port: int = 0,
    no_browser: bool = False,
    print_url: bool = True,
) -> int:
    """Start local loopback server and open standalone chromeless desktop window."""
    server = create_server(host="127.0.0.1", port=port, auto_shutdown=not no_browser)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    if print_url and sys.stdout is not None:
        try:
            print(f"trace-diff listening on {url}", flush=True)
        except OSError:
            pass

    serve_thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
    serve_thread.start()

    browser_proc: Optional[subprocess.Popen[bytes]] = None
    temp_profile: Optional[str] = None

    if not no_browser:
        browser_bin = _find_chromium_binary()
        if browser_bin:
            temp_profile = tempfile.mkdtemp(prefix="tracediff-app-")
            cmd = [
                browser_bin,
                f"--app={url}",
                f"--user-data-dir={temp_profile}",
                "--window-size=1320,860",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-sync",
            ]
            creationflags = 0
            if sys.platform.startswith("win"):
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                browser_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            except OSError:
                webbrowser.open(url)
        else:
            webbrowser.open(url)

    def _handle_sig(_signum: int, _frame: object) -> None:
        server.request_shutdown(immediate=True)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_sig)
            except (ValueError, OSError):
                pass

    try:
        while serve_thread.is_alive():
            if server.should_exit():
                server.shutdown()
                break
            if browser_proc is not None and browser_proc.poll() is not None:
                # Give brief grace period in case Chromium handed off to a helper process
                time.sleep(1.0)
                if server.should_exit() or not server.client_seen:
                    server.shutdown()
                    break
            time.sleep(0.25)
    except KeyboardInterrupt:
        server.shutdown()
    finally:
        server.server_close()
        if temp_profile:
            # Clean up isolated temporary profile directory best-effort
            for _ in range(3):
                try:
                    shutil.rmtree(temp_profile, ignore_errors=False)
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                shutil.rmtree(temp_profile, ignore_errors=True)

    return 0


def main() -> int:
    """Standalone desktop entrypoint (used by TraceDiff.exe)."""
    import argparse

    parser = argparse.ArgumentParser(prog="TraceDiff", add_help=True)
    parser.add_argument("--port", type=int, default=0, help="Bind port (default: auto)")
    parser.add_argument("--no-browser", action="store_true", help="Run server without opening a window")
    args = parser.parse_args()
    return launch_app(port=args.port, no_browser=args.no_browser, print_url=args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
