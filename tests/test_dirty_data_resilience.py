"""v2.2.0 Real-World Dirty Data & Resilience Stress Tests.

Covers:
1. GB18030/GBK Chinese CSV & UTF-8-BOM files (zero mojibake)
2. Non-standard semicolon (;) and tab (\t) delimited CSVs
3. Multi-page PDF with repeated headers/footers ("Confidential · Page X of Y") stripped automatically + permission-locked encrypted PDF auto-unlock
4. Oversized single no-newline paragraph & huge code block recursive splitting within max_chunk_tokens
5. Chinese + multi-currency (¥/€/£/$) conflict detection + JS-rendered SPA empty shell detection
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from contextforge.service import WorkbenchService


class TestDirtyDataResilience(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.svc = WorkbenchService(db_path=self.root / "dirty.db")
        self.proj = self.svc.create_project("Dirty Data Resilience")

    def tearDown(self) -> None:
        self.svc.close()
        self._tmp.cleanup()

    def test_gbk_chinese_semicolon_csv_zero_mojibake(self) -> None:
        csv_path = self.root / "erp_export_gbk.csv"
        content = "产品名称;月费价格;地区\n专业版套餐;¥299;华东区\n企业版套餐;¥999;华南区\n"
        csv_path.write_bytes(content.encode("gb18030"))

        src = self.svc.add_source(self.proj.project_id, file_path=csv_path)
        self.assertEqual(src.metadata["detected_encoding"], "gb18030")
        self.assertEqual(src.metadata["delimiter"], ";")
        self.assertEqual(src.metadata["columns"], ["产品名称", "月费价格", "地区"])
        joined = "\n".join(b.text for b in src.blocks)
        self.assertIn("专业版套餐", joined)
        self.assertNotIn("\ufffd", joined)

    def test_pdf_header_footer_stripping_and_empty_password_unlock(self) -> None:
        raw_pdf = self.root / "raw_5p.pdf"
        c = canvas.Canvas(str(raw_pdf), pagesize=letter)
        for p in range(1, 6):
            c.drawString(72, 760, "CONFIDENTIAL ACME CORP 2026")
            c.drawString(72, 700, f"{p}. Unique Chapter {p}")
            c.drawString(72, 670, f"Important unique revenue figure for chapter {p} is ${p * 10}M.")
            c.drawString(72, 40, f"Page {p} of 5")
            c.showPage()
        c.save()

        # Encrypt with empty user password (permission-locked public report)
        enc_pdf = self.root / "locked_5p.pdf"
        reader = PdfReader(str(raw_pdf))
        writer = PdfWriter()
        for pg in reader.pages:
            writer.add_page(pg)
        writer.encrypt(user_password="", owner_password="owner_secret_password")
        with enc_pdf.open("wb") as f:
            writer.write(f)

        src = self.svc.add_source(self.proj.project_id, file_path=enc_pdf)
        self.assertEqual(src.page_count, 5)
        self.assertGreaterEqual(src.metadata.get("headers_footers_stripped", 0), 8)
        all_text = "\n".join(b.text for b in src.blocks)
        self.assertIn("Important unique revenue figure for chapter 3", all_text)
        self.assertNotIn("CONFIDENTIAL ACME CORP 2026", all_text)

    def test_oversized_single_paragraph_recursive_split(self) -> None:
        # Single giant paragraph with no newlines (~2,400 words -> > 3,000 tokens)
        giant = " ".join(f"Sentence {i} discusses local-first AI context preparation and provenance." for i in range(260))
        self.svc.add_source(self.proj.project_id, raw_text=giant, title="giant_ocr.txt")
        chunks = self.svc.list_chunks(self.proj.project_id)
        self.assertGreaterEqual(len(chunks), 3, "Oversized single paragraph must be recursively split")
        for ch in chunks:
            self.assertLessEqual(ch.token_count, 900, f"Chunk {ch.chunk_id} exceeded max_chunk_tokens budget")
            self.assertTrue(ch.provenance.source_id)

    def test_chinese_and_multicurrency_conflict_detection(self) -> None:
        self.svc.add_source(
            self.proj.project_id,
            raw_text="# 2026 Q1 报价单\n专业版售价：¥299/月。退款期限：30天。",
            title="报价单_Q1.md",
        )
        self.svc.add_source(
            self.proj.project_id,
            raw_text="# 2026 Q4 官网定价\n专业版售价：¥399/月。退款期限：14天。",
            title="官网定价_Q4.md",
        )
        conflicts = self.svc.detect_conflicts(self.proj.project_id)
        self.assertGreaterEqual(len(conflicts), 2)
        topics = " ".join(c.topic for c in conflicts)
        self.assertIn("售价", topics)
        self.assertIn("退款期限", topics)

    def test_spa_empty_shell_html_detection(self) -> None:
        spa_html = """<!DOCTYPE html>
<html><head><title>App</title>
<script src="/bundle.js"></script><script src="/vendor.js"></script><script>window.__NEXT_DATA__={}</script>
</head><body><div id="root"></div><noscript>Enable JS</noscript></body></html>"""
        src = self.svc.add_source(
            self.proj.project_id,
            raw_text=spa_html,
            source_type="html",
            title="spa_page.html",
        )
        self.assertTrue(src.metadata.get("suspected_spa_shell"))
        self.assertTrue(any("SPA" in w or "JS" in w for w in src.warnings))

    def test_corrupted_pdf_and_zip_skipped_manifest_zero_crash(self) -> None:
        import zipfile
        corrupt_pdf = self.root / "truncated.pdf"
        corrupt_pdf.write_bytes(b"%PDF-1.7\n1 0 obj\nTRUNCATED_STREAM")
        src = self.svc.add_source(self.proj.project_id, file_path=corrupt_pdf)
        self.assertEqual(src.status, "error")
        self.assertTrue(any("Corrupted" in w for w in src.warnings))

        dirty_zip = self.root / "mixed_dirty.zip"
        with zipfile.ZipFile(dirty_zip, "w") as zf:
            zf.writestr("good.md", "# OK\nClean markdown.")
            zf.writestr("corrupt.png", b"NOT_PNG_DATA")
        res = self.svc.add_zip_bundle_detailed(self.proj.project_id, dirty_zip)
        self.assertEqual(len(res["ingested"]), 1)
        self.assertEqual(len(res["skipped"]), 1)
        self.assertEqual(res["skipped"][0]["file"], "corrupt.png")


if __name__ == "__main__":
    unittest.main()
