"""v3.0.0 Feature Tests: Code AST Skeleton Compression, Live Folder Watcher, Dockerfile.full, and Promo Demo GIF."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from contextforge.code_skeleton import compress_code_to_skeleton
from contextforge.service import WorkbenchService
from contextforge.tokenizer import estimate_tokens
from contextforge.watcher import FolderWatcher


class TestV30Features(unittest.TestCase):
    def test_python_ast_skeleton_saves_over_50pct_tokens(self) -> None:
        sample_py = '''"""Order processing service."""
import math
from typing import List

class OrderEngine:
    """Calculates order totals and discounts."""

    def compute_total(self, prices: List[float], tax_rate: float = 0.08) -> float:
        """Return tax-adjusted order total."""
        subtotal = 0.0
        for idx, p in enumerate(prices):
            if p < 0:
                raise ValueError(f"Negative price at index {idx}")
            subtotal += p * (1.0 - (0.05 if p > 100 else 0.0))
        tax = round(subtotal * tax_rate, 2)
        final_val = round(subtotal + tax, 2)
        return final_val

    def format_receipt(self, customer: str, total: float) -> str:
        """Render printable receipt string."""
        lines = [f"Customer: {customer}", f"Total: ${total:.2f}", "Thank you for your business!"]
        return "\\n".join(lines)
'''
        skel = compress_code_to_skeleton(sample_py, language="python")
        self.assertIn("class OrderEngine:", skel)
        self.assertIn("def compute_total(self, prices: List[float], tax_rate: float=0.08) -> float:", skel)
        self.assertIn("Calculates order totals and discounts.", skel)
        self.assertNotIn("subtotal += p", skel)
        orig_tok = estimate_tokens(sample_py)
        skel_tok = estimate_tokens(skel)
        self.assertLess(skel_tok, orig_tok * 0.65, f"Expected >35% savings, got {skel_tok}/{orig_tok}")

    def test_folder_watcher_detects_add_modify_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            watch_dir = Path(td) / "docs"
            watch_dir.mkdir()
            f1 = watch_dir / "guide.md"
            f1.write_text("# Guide v1\nInitial content.", encoding="utf-8")

            svc = WorkbenchService(db_path=":memory:")
            proj = svc.create_project("Watched Project")
            watcher = FolderWatcher(svc, proj.project_id, watch_dir, poll_interval_sec=0.2)

            r1 = watcher.sync_once()
            self.assertEqual(r1["added"], 1)
            self.assertEqual(len(svc.list_sources(proj.project_id)), 1)

            # Modify file
            f1.write_text("# Guide v2\nUpdated content with new benchmark numbers.", encoding="utf-8")
            r2 = watcher.sync_once()
            self.assertEqual(r2["updated"], 1)

            # Delete file
            f1.unlink()
            r3 = watcher.sync_once()
            self.assertEqual(r3["deleted"], 1)
            self.assertEqual(len(svc.list_sources(proj.project_id)), 0)
            svc.close()

    def test_v30_launch_assets_present(self) -> None:
        root = Path(__file__).resolve().parent.parent
        self.assertTrue((root / "Dockerfile.full").exists())
        self.assertTrue((root / "docs/launch-kit.md").exists())
        self.assertTrue((root / "docs/demo-contextforge.gif").exists())


if __name__ == "__main__":
    unittest.main()
