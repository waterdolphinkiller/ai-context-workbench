"""v3.2.0 Human-Centric UX Tests: Simple/Pro Mode Progressive Disclosure, Anywhere Paste, Overview Summary Card, and Original PDF Page Viewer Endpoint."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from apps.server.main import create_app


class TestV32HumanUx(unittest.TestCase):
    def test_original_pdf_raw_endpoint_serves_uploaded_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdf_p = root / "sample.pdf"
            c = canvas.Canvas(str(pdf_p), pagesize=letter)
            c.drawString(72, 720, "Original Visual PDF Page 1")
            c.showPage()
            c.save()

            app = create_app(db_path=root / "ux.db")
            client = TestClient(app)
            pid = client.post("/api/projects", json={"name": "Visual PDF Test"}).json()["project_id"]

            with pdf_p.open("rb") as f:
                up = client.post(f"/api/projects/{pid}/sources/upload", files={"file": ("sample.pdf", f, "application/pdf")})
            self.assertEqual(up.status_code, 200)
            sid = up.json()["source_id"]

            raw_resp = client.get(f"/api/sources/{sid}/raw")
            self.assertEqual(raw_resp.status_code, 200)
            self.assertEqual(raw_resp.headers["content-type"], "application/pdf")
            self.assertTrue(raw_resp.content.startswith(b"%PDF"))
            # close the app's service (jobs + SQLite) so the temp dir can be removed (Windows)
            app.state.service.close()

    def test_frontend_has_simple_pro_toggle_global_paste_overview_and_pdf_viewer(self) -> None:
        root = Path(__file__).resolve().parent.parent
        html = (root / "apps/web/index.html").read_text(encoding="utf-8")
        js = (root / "apps/web/app.js").read_text(encoding="utf-8")
        self.assertIn('id="btnToggleProMode"', html)
        self.assertIn('data-tab="overview"', html)
        self.assertIn("renderOverviewTab", js)
        self.assertIn('addEventListener("paste"', js)
        self.assertIn("/api/sources/${ch.source_id}/raw", js)
        self.assertIn('id="globalDropOverlay"', html)
        self.assertIn("dag-stage-pill", js)


if __name__ == "__main__":
    unittest.main()
