"""Engineering Benchmark Runner for AI Context Workbench (ContextForge).

Measures real P95 latency and provenance coverage across synthetic datasets
on the current machine (never fabricated numbers).
"""

from __future__ import annotations

import json
import platform
import statistics
import tempfile
import time
from pathlib import Path

from contextforge.service import WorkbenchService
from fixtures.generate_fixtures import generate_all_fixtures


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, int(len(s) * 0.95))
    return round(s[idx], 2)


def run_benchmarks() -> dict:
    with tempfile.TemporaryDirectory() as td:
        fix_dir = Path(td) / "fixtures"
        fixtures = generate_all_fixtures(fix_dir)
        svc = WorkbenchService(db_path=":memory:")
        proj = svc.create_project("Benchmark Project")

        results = {}
        for name in ["pdf", "docx", "xlsx", "pptx", "csv", "json", "html", "vtt", "repo"]:
            timings_ms = []
            for _ in range(5):
                t0 = time.perf_counter()
                svc.add_source(proj.project_id, file_path=fixtures[name], title=f"bench_{name}")
                timings_ms.append((time.perf_counter() - t0) * 1000.0)
            results[name] = {
                "runs": 5,
                "median_ms": round(statistics.median(timings_ms), 2),
                "p95_ms": _p95(timings_ms),
            }

        # Context Pack ZIP export benchmark
        export_ms = []
        for _ in range(5):
            t0 = time.perf_counter()
            svc.export_zip(proj.project_id, pack_variant="optimized")
            export_ms.append((time.perf_counter() - t0) * 1000.0)
        results["context_pack_zip_export"] = {
            "runs": 5,
            "median_ms": round(statistics.median(export_ms), 2),
            "p95_ms": _p95(export_ms),
        }

        manifest, _, _ = svc.build_context_pack(proj.project_id)
        svc.close()

        report = {
            "environment": {
                "python": platform.python_version(),
                "system": platform.system(),
                "machine": platform.machine(),
            },
            "provenance_coverage_pct": manifest.provenance_coverage_pct,
            "redactions_applied": manifest.redactions_applied,
            "benchmarks": results,
        }
        return report


if __name__ == "__main__":
    rep = run_benchmarks()
    print(json.dumps(rep, indent=2))
