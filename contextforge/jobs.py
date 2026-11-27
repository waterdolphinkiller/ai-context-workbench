"""Cancellable Async Job Manager for long-running ingestion, crawl, and build tasks.

Meets the < 1 second cancellation response engineering target via cooperative CancellationToken.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from contextforge.models import short_id, utc_now_iso


class JobCancelledError(RuntimeError):
    """Raised inside a worker when its CancellationToken is triggered."""


class CancellationToken:
    """Thread-safe cooperative cancellation token checked at stage/page/batch boundaries."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self.cancelled_at: Optional[float] = None

    def cancel(self) -> None:
        if not self._event.is_set():
            self.cancelled_at = time.perf_counter()
            self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise JobCancelledError("Job cancelled by user.")


@dataclass
class JobRecord:
    job_id: str
    kind: str
    status: str = "queued"  # queued, running, completed, cancelled, failed
    progress_pct: float = 0.0
    message: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    cancel_latency_ms: Optional[float] = None
    result: Any = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "progress_pct": self.progress_pct,
            "message": self.message,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "cancel_latency_ms": self.cancel_latency_ms,
            "result": self.result,
            "error": self.error,
        }


class JobManager:
    """Background worker pool with instant cooperative cancellation and live progress."""

    def __init__(self, max_workers: int = 4) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cf-job")
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobRecord] = {}
        self._tokens: Dict[str, CancellationToken] = {}

    def submit(
        self,
        kind: str,
        fn: Callable[[CancellationToken, Callable[[float, str], None]], Any],
    ) -> JobRecord:
        job_id = short_id("job")
        rec = JobRecord(job_id=job_id, kind=kind, status="queued")
        token = CancellationToken()
        with self._lock:
            self._jobs[job_id] = rec
            self._tokens[job_id] = token

        def update_progress(pct: float, msg: str = "") -> None:
            with self._lock:
                rec.progress_pct = round(max(0.0, min(100.0, pct)), 1)
                if msg:
                    rec.message = msg

        def runner() -> None:
            with self._lock:
                if token.is_cancelled:
                    rec.status = "cancelled"
                    rec.finished_at = utc_now_iso()
                    return
                rec.status = "running"
                rec.started_at = utc_now_iso()
            try:
                out = fn(token, update_progress)
                token.raise_if_cancelled()
                with self._lock:
                    rec.status = "completed"
                    rec.progress_pct = 100.0
                    rec.result = out
                    rec.finished_at = utc_now_iso()
            except JobCancelledError:
                with self._lock:
                    rec.status = "cancelled"
                    rec.message = "Cancelled cleanly."
                    rec.finished_at = utc_now_iso()
                    if token.cancelled_at is not None:
                        rec.cancel_latency_ms = round((time.perf_counter() - token.cancelled_at) * 1000.0, 2)
            except Exception as exc:
                with self._lock:
                    rec.status = "failed"
                    rec.error = str(exc)
                    rec.finished_at = utc_now_iso()

        self._pool.submit(runner)
        return rec

    def cancel(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            token = self._tokens.get(job_id)
            rec = self._jobs.get(job_id)
            if not token or not rec:
                return None
            token.cancel()
            if rec.status == "queued":
                rec.status = "cancelled"
                rec.finished_at = utc_now_iso()
                rec.cancel_latency_ms = 0.0
            return rec

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [j.to_dict() for j in self._jobs.values()]

    def shutdown(self, wait: bool = False) -> None:
        self._pool.shutdown(wait=wait)
