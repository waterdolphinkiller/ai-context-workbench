"""v3.3.0 High-Concurrency Regression Tests: SQLite RLock, busy_timeout, 16MB Page Cache, and Atomic Version Numbering."""

from __future__ import annotations

import concurrent.futures
import tempfile
import unittest
from pathlib import Path

from contextforge.service import WorkbenchService


class TestV33Concurrency(unittest.TestCase):
    def test_15_thread_concurrent_writes_reads_and_atomic_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "concurrent_v33.db"
            svc = WorkbenchService(db_path=db)
            proj = svc.create_project("Concurrency Fortress")
            pid = proj.project_id
            svc.add_source(pid, raw_text="# Seed\nPro plan price: $49/mo. Refund window: 30 days.", title="seed.md")

            errors = []
            snap_numbers = []

            def worker(idx: int) -> str:
                try:
                    if idx < 5:
                        svc.add_source(pid, raw_text=f"# Concurrent {idx}\nPrice: ${50 + idx}/mo.", title=f"c_{idx}.md")
                        return "write"
                    elif idx < 11:
                        v = svc.snapshot_version(pid, label=f"snap-{idx}")
                        snap_numbers.append(v.version_number)
                        return f"v{v.version_number}"
                    elif idx < 14:
                        for _ in range(15):
                            hits = svc.search_context(pid, "price refund", limit=5)
                            self.assertGreaterEqual(len(hits), 1)
                        return "read"
                    else:
                        z = svc.export_zip(pid, pack_variant="optimized")
                        self.assertGreater(len(z), 200)
                        return "zip"
                except Exception as exc:
                    errors.append(f"worker-{idx}: {type(exc).__name__}: {exc}")
                    return "err"

            with concurrent.futures.ThreadPoolExecutor(max_workers=15) as ex:
                futs = [ex.submit(worker, i) for i in range(15)]
                concurrent.futures.wait(futs)

            svc.close()
            self.assertEqual(errors, [], f"Concurrent errors occurred: {errors}")
            self.assertEqual(len(snap_numbers), 6)
            self.assertEqual(len(set(snap_numbers)), 6, f"Duplicate version numbers under concurrency: {snap_numbers}")


if __name__ == "__main__":
    unittest.main()
