"""Automated Tests for the Double-Click Desktop Launcher (PyInstaller-compatible)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from apps.desktop.launcher import find_available_port, get_default_data_dir, wait_for_health


class TestDesktopLauncher(unittest.TestCase):
    def test_port_finder_and_data_dir(self) -> None:
        port = find_available_port(preferred=18765)
        self.assertGreaterEqual(port, 1024)
        data_dir = get_default_data_dir()
        self.assertTrue(data_dir.exists())

    def test_desktop_launcher_boots_and_serves_ui_and_health(self) -> None:
        port = find_available_port(preferred=18865)
        # The launcher runs in a separate process; on Windows its database file can stay locked
        # for a moment after the process exits, so a failed temp-dir cleanup must not fail the test.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db = Path(td) / "desktop_test.db"
            proc = subprocess.Popen(
                [sys.executable, "-m", "apps.desktop.launcher", "--port", str(port), "--no-browser", "--db", str(db)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                base = f"http://127.0.0.1:{port}"
                self.assertTrue(wait_for_health(f"{base}/api/health", timeout_seconds=10.0), "Desktop launcher failed to become healthy")
                with urllib.request.urlopen(f"{base}/", timeout=3.0) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("Prepare better context for every AI.", resp.read().decode("utf-8"))
                with urllib.request.urlopen(f"{base}/llms.txt", timeout=3.0) as resp:
                    self.assertEqual(resp.status, 200)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
