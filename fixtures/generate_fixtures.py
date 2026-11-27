"""Generate reproducible, license-clean synthetic test fixtures for ContextForge."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from docx import Document as DocxDocument
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def generate_all_fixtures(base_dir: Path) -> dict[str, Path]:
    base_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # 1. Multi-page PDF with headings, tables, and a pricing claim
    pdf_path = base_dir / "annual_report_2026.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    c.setTitle("Annual Report 2026")
    c.drawString(72, 740, "ANNUAL REPORT 2026")
    c.drawString(72, 710, "1. Financial Performance")
    c.drawString(72, 685, "Pro plan price: $49/month. Refund window: 30 days.")
    c.drawString(72, 660, "Annual ARR grew to $14.2M across enterprise teams.")
    c.drawString(72, 630, "Metric | FY2025 | FY2026")
    c.drawString(72, 612, "ARR | $11.8M | $14.2M")
    c.drawString(72, 594, "Retention | 92% | 95%")
    c.showPage()
    c.drawString(72, 740, "2. Security Architecture")
    c.drawString(72, 710, "Local-first processing keeps sensitive documents on the user machine.")
    c.drawString(72, 685, "Demo secret for redaction test: sk-proj-1234567890abcdefghijklmno")
    c.showPage()
    c.save()
    paths["pdf"] = pdf_path

    # 2. DOCX with headings, paragraphs, and table
    docx_path = base_dir / "product_spec.docx"
    doc = DocxDocument()
    doc.core_properties.title = "ContextForge Product Spec"
    doc.add_heading("ContextForge Architecture", level=1)
    doc.add_paragraph("Local-first processing keeps sensitive documents on the user machine.")
    doc.add_heading("Parser Matrix", level=2)
    tbl = doc.add_table(rows=3, cols=3)
    headers = ["Parser", "Best For", "Local"]
    rows_data = [["Docling", "Complex PDF & Tables", "Yes"], ["MarkItDown", "Fast Multi-Format", "Yes"]]
    for i, h in enumerate(headers):
        tbl.rows[0].cells[i].text = h
    for r_idx, r in enumerate(rows_data, start=1):
        for c_idx, val in enumerate(r):
            tbl.rows[r_idx].cells[c_idx].text = val
    doc.save(str(docx_path))
    paths["docx"] = docx_path

    # 3. XLSX with 2 sheets
    xlsx_path = base_dir / "metrics.xlsx"
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Quarterly"
    ws1.append(["Quarter", "Revenue", "Users"])
    ws1.append(["2026-Q1", 3100000, 12400])
    ws1.append(["2026-Q2", 3600000, 15900])
    ws2 = wb.create_sheet("Benchmarks")
    ws2.append(["Dataset", "Target_P95_Sec"])
    ws2.append(["PDF-10p", 5])
    ws2.append(["CSV-100k", 10])
    wb.save(str(xlsx_path))
    paths["xlsx"] = xlsx_path

    # 4. PPTX with 2 slides
    pptx_path = base_dir / "roadmap_deck.pptx"
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "ContextForge 2026 Roadmap"
    s1.placeholders[1].text = "Phase 1: Local Context Builder\nPhase 2: Evidence & Quality"
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "MCP & CLI Integration"
    s2.placeholders[1].text = "Read-only JSON-RPC MCP Server for Cursor and Claude Code."
    prs.save(str(pptx_path))
    paths["pptx"] = pptx_path

    # 5. CSV
    csv_path = base_dir / "rate_limits.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tier", "requests_per_min", "max_pack_mb"])
        w.writerow(["community", "120", "100"])
        w.writerow(["pro", "600", "500"])
    paths["csv"] = csv_path

    # 6. JSON
    json_path = base_dir / "config.json"
    json_path.write_text(
        json.dumps({"app": "ContextForge", "api_version": "v1.0", "default_timeout": "30s"}, indent=2),
        encoding="utf-8",
    )
    paths["json"] = json_path

    # 7. HTML with conflicting price + nav/footer boilerplate
    html_path = base_dir / "pricing_live.html"
    html_path.write_text(
        """<!DOCTYPE html>
<html><head><title>Pricing Live</title></head>
<body>
<nav>Home | Pricing | Login</nav>
<main>
  <h1>ContextForge Pricing</h1>
  <p>Pro plan price: $59/month starting Q4 2026.</p>
  <p>Local-first processing keeps sensitive documents on the user machine.</p>
  <p>All rights reserved © 2026 ContextForge.</p>
</main>
<footer>Privacy Policy | Terms of Service</footer>
</body></html>
""",
        encoding="utf-8",
    )
    paths["html"] = html_path

    # 8. WebVTT YouTube transcript
    vtt_path = base_dir / "interview.vtt"
    vtt_path.write_text(
        """WEBVTT

00:00:01.000 --> 00:00:05.500
Welcome to the ContextForge engineering walkthrough.

00:00:05.500 --> 00:00:11.000
Every chunk preserves exact page, slide, or timestamp provenance.
""",
        encoding="utf-8",
    )
    paths["vtt"] = vtt_path

    # 9. PNG Image
    img_path = base_dir / "architecture_diagram.png"
    img = Image.new("RGB", (320, 180), color=(15, 107, 84))
    img.save(str(img_path))
    paths["image"] = img_path

    # 10. Mini Code Repo
    repo_dir = base_dir / "sample_repo"
    repo_dir.mkdir(exist_ok=True)
    (repo_dir / "README.md").write_text("# Sample Repo\nDemonstrates codebase indexing.\n", encoding="utf-8")
    (repo_dir / "main.py").write_text("def greet(name: str) -> str:\n    return f'Hello {name}'\n", encoding="utf-8")
    paths["repo"] = repo_dir

    return paths


if __name__ == "__main__":
    out = generate_all_fixtures(Path(__file__).resolve().parent / "generated")
    print(f"Generated {len(out)} fixture sets in fixtures/generated/")
