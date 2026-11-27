"""Zero-Dependency Local Folder Watcher (v3.0.0).

Monitors a local directory for added, modified, or deleted files (respecting .gitignore)
and incrementally syncs changes into WorkbenchService so SQLite FTS5 and MCP stay live.
"""

from __future__ import annotations

import fnmatch
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from contextforge.parsers.office_adapter import IGNORED_DIRS

WATCHABLE_EXTENSIONS = {
    ".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".tsv", ".json", ".jsonl", ".ndjson",
    ".md", ".markdown", ".txt", ".html", ".htm", ".xml", ".yaml", ".yml", ".eml",
    ".mbox", ".epub", ".rtf", ".vtt", ".srt", ".py", ".ts", ".tsx", ".js", ".jsx",
    ".go", ".rs", ".java", ".c", ".cpp", ".sql",
}


class FolderWatcher:
    """Background polling watcher that incrementally syncs local folder edits into a project."""

    def __init__(
        self,
        service: Any,
        project_id: str,
        folder_path: Path,
        poll_interval_sec: float = 1.5,
    ) -> None:
        self.service = service
        self.project_id = project_id
        self.folder_path = folder_path.resolve()
        self.poll_interval_sec = max(0.1, poll_interval_sec)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        # rel_path -> (mtime_ns, size, source_id)
        self._state: Dict[str, Tuple[int, int, str]] = {}
        self.sync_count = 0
        self.last_changes: List[str] = []

    def _load_gitignore(self) -> List[str]:
        gi = self.folder_path / ".gitignore"
        if not gi.exists():
            return []
        return [
            ln.strip().rstrip("/")
            for ln in gi.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]

    def _scan_files(self) -> Dict[str, Tuple[int, int, Path]]:
        patterns = self._load_gitignore()
        found: Dict[str, Tuple[int, int, Path]] = {}
        if not self.folder_path.exists():
            return found
        for p in sorted(self.folder_path.rglob("*")):
            if not p.is_file():
                continue
            if any(part in IGNORED_DIRS for part in p.parts):
                continue
            if p.suffix.lower() not in WATCHABLE_EXTENSIONS:
                continue
            rel = str(p.relative_to(self.folder_path))
            if any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(p.name, pat) for pat in patterns):
                continue
            st = p.stat()
            found[rel] = (st.st_mtime_ns, st.st_size, p)
        return found

    def sync_once(self) -> Dict[str, Any]:
        """Perform a single incremental sync pass. Returns added/updated/deleted counts."""
        current = self._scan_files()
        added, updated, deleted = 0, 0, 0
        changes: List[str] = []

        # Detect deletions
        for rel in list(self._state.keys()):
            if rel not in current:
                _, _, sid = self._state.pop(rel)
                self.service.delete_source(sid)
                deleted += 1
                changes.append(f"deleted:{rel}")

        # Detect additions & modifications
        for rel, (mtime_ns, size, path_obj) in current.items():
            prev = self._state.get(rel)
            if prev is None:
                src = self.service.add_source(self.project_id, file_path=path_obj, title=rel)
                self._state[rel] = (mtime_ns, size, src.source_id)
                added += 1
                changes.append(f"added:{rel}")
            elif prev[0] != mtime_ns or prev[1] != size:
                self.service.delete_source(prev[2])
                src = self.service.add_source(self.project_id, file_path=path_obj, title=rel)
                self._state[rel] = (mtime_ns, size, src.source_id)
                updated += 1
                changes.append(f"updated:{rel}")

        self.sync_count += 1
        self.last_changes = changes
        return {"added": added, "updated": updated, "deleted": deleted, "changes": changes}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.sync_once()

        def _loop() -> None:
            while not self._stop_event.wait(self.poll_interval_sec):
                try:
                    self.sync_once()
                except Exception:
                    continue

        self._thread = threading.Thread(target=_loop, daemon=True, name=f"cf-watch-{self.project_id}")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def status(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "folder_path": str(self.folder_path),
            "running": bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set()),
            "tracked_files": len(self._state),
            "sync_count": self.sync_count,
            "last_changes": self.last_changes,
        }
