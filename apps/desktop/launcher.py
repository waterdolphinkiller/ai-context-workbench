"""Double-Click Desktop Launcher for AI Context Workbench (ContextForge).

When packaged via PyInstaller into macOS (.app / .dmg) or Windows (.exe):
1. Resolves native OS user data directory for persistent SQLite WAL storage.
2. Finds an available localhost port (default 8765, auto-fallback if busy).
3. Boots the local-first FastAPI + Uvicorn engine in a background thread.
4. Waits until /api/health responds 200 OK, then opens the default browser automatically.
"""

from __future__ import annotations

import argparse
import os
import platform
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from apps.server.main import create_app


def get_default_data_dir() -> Path:
    """Return native per-user writable data directory (safe inside read-only macOS .app bundles)."""
    sys_name = platform.system()
    if sys_name == "Darwin":
        base = Path.home() / "Library" / "Application Support" / "ContextForge"
    elif sys_name == "Windows":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local_app) / "ContextForge"
    else:
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        base = Path(xdg) / "contextforge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def find_available_port(preferred: int = 8765, host: str = "127.0.0.1") -> int:
    for port in [preferred, *range(preferred + 1, preferred + 50)]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def wait_for_health(url: str, timeout_seconds: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def run_desktop_app(
    preferred_port: int = 8765,
    open_browser: bool = True,
    db_path: Path | None = None,
) -> None:
    host = "127.0.0.1"
    port = find_available_port(preferred=preferred_port, host=host)
    resolved_db = db_path or (get_default_data_dir() / "workbench.db")
    os.environ["CONTEXTFORGE_DB"] = str(resolved_db)

    app = create_app(db_path=resolved_db)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://{host}:{port}"
    ready = wait_for_health(f"{base_url}/api/health", timeout_seconds=12.0)
    if ready:
        print(f"ContextForge Local Engine running at {base_url} (DB: {resolved_db})", flush=True)
        if open_browser:
            webbrowser.open(base_url)
    else:
        print("Warning: ContextForge server did not report healthy in time.", file=sys.stderr, flush=True)

    try:
        while thread.is_alive():
            thread.join(timeout=0.5)
    except KeyboardInterrupt:
        server.should_exit = True
        thread.join(timeout=3.0)


def main() -> int:
    parser = argparse.ArgumentParser(description="ContextForge Double-Click Desktop Launcher")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Start server without launching browser")
    parser.add_argument("--db", type=str, default=None, help="Optional custom SQLite DB path")
    args = parser.parse_args()
    run_desktop_app(
        preferred_port=args.port,
        open_browser=not args.no_browser,
        db_path=Path(args.db) if args.db else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
