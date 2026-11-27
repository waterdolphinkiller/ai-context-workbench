"""Innovation 3: Extraction Quality Scorecard.

Performs 10 concrete, inspectable quality checks instead of an opaque "AI Ready Score".
Every flagged issue points back to exact source locations (page, line, sheet, or block ID).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import List

from contextforge.models import (
    BlockType,
    ExtractionQualityReport,
    QualityCheckItem,
    SourceRecord,
)


def evaluate_extraction_quality(source: SourceRecord) -> ExtractionQualityReport:
    blocks = source.blocks
    checks: List[QualityCheckItem] = []

    # 1. Page coverage & empty pages
    empty_pages: List[int] = list(source.metadata.get("empty_pages", []))
    total_pages = source.page_count
    if total_pages is not None and total_pages > 0:
        covered_pages = {b.provenance.page for b in blocks if b.provenance.page is not None}
        missing = sorted(set(range(1, total_pages + 1)) - covered_pages)
        for mp in missing:
            if mp not in empty_pages:
                empty_pages.append(mp)
        empty_pages = sorted(set(empty_pages))
        if empty_pages:
            checks.append(
                QualityCheckItem(
                    check_id="page_coverage",
                    label="Page coverage & empty pages",
                    status="warn",
                    detail=f"{len(empty_pages)} of {total_pages} page(s) yielded no extractable text.",
                    affected_locations=[f"p.{p}" for p in empty_pages[:20]],
                    metric_value=round((total_pages - len(empty_pages)) / total_pages * 100, 1),
                )
            )
        else:
            checks.append(
                QualityCheckItem(
                    check_id="page_coverage",
                    label="Page coverage & empty pages",
                    status="pass",
                    detail=f"All {total_pages} page(s)/sheet(s)/slide(s) extracted with text.",
                    metric_value=100.0,
                )
            )
    else:
        checks.append(
            QualityCheckItem(
                check_id="page_coverage",
                label="Page coverage",
                status="info",
                detail=f"Non-paginated source ({source.source_type.value}) with {len(blocks)} structured block(s).",
            )
        )

    # 2. Heading & section structure
    headings = [b for b in blocks if b.type == BlockType.HEADING]
    checks.append(
        QualityCheckItem(
            check_id="heading_structure",
            label="Heading & section hierarchy",
            status="pass" if headings else ("warn" if len(blocks) > 5 else "info"),
            detail=(
                f"Preserved {len(headings)} heading block(s) across sections."
                if headings
                else "No explicit headings detected; chunking will rely on paragraph boundaries."
            ),
            metric_value=float(len(headings)),
        )
    )

    # 3. Table column alignment integrity
    tables = [b for b in blocks if b.type == BlockType.TABLE]
    broken_table_locs: List[str] = []
    for tb in tables:
        if tb.table_rows:
            widths = {len(r) for r in tb.table_rows if r}
            if len(widths) > 1:
                broken_table_locs.append(tb.provenance.format_locator())
    checks.append(
        QualityCheckItem(
            check_id="table_integrity",
            label="Table column alignment",
            status="warn" if broken_table_locs else "pass",
            detail=(
                f"{len(broken_table_locs)} of {len(tables)} table(s) have inconsistent column counts."
                if broken_table_locs
                else f"{len(tables)} table(s) verified with consistent columns."
            ),
            affected_locations=broken_table_locs[:10],
            metric_value=float(len(tables) - len(broken_table_locs)),
        )
    )

    # 4. OCR readiness / confidence
    ocr_recommended = bool(source.metadata.get("ocr_recommended")) or len(empty_pages) > 0
    ocr_status = "recommended" if ocr_recommended else "not_needed"
    checks.append(
        QualityCheckItem(
            check_id="ocr_status",
            label="OCR & scanned content check",
            status="warn" if ocr_recommended else "pass",
            detail=(
                "Scanned or image-only regions detected; run local OCR backend for full text."
                if ocr_recommended
                else "Native digital text detected; OCR not required."
            ),
            affected_locations=[f"p.{p}" for p in empty_pages[:10]],
        )
    )

    # 5. Image references
    images = [b for b in blocks if b.type == BlockType.IMAGE]
    checks.append(
        QualityCheckItem(
            check_id="image_references",
            label="Embedded images & captions",
            status="info" if images else "pass",
            detail=f"{len(images)} image reference(s) tracked in IR." if images else "No uncaptioned image blocks detected.",
            metric_value=float(len(images)),
        )
    )

    # 6. Code block fence balance
    code_blocks = [b for b in blocks if b.type == BlockType.CODE]
    broken_code_locs = [
        b.provenance.format_locator()
        for b in code_blocks
        if b.text.count("```") % 2 != 0
    ]
    checks.append(
        QualityCheckItem(
            check_id="code_blocks",
            label="Code block integrity",
            status="warn" if broken_code_locs else "pass",
            detail=(
                f"{len(broken_code_locs)} code block(s) have unbalanced fences."
                if broken_code_locs
                else f"{len(code_blocks)} code block(s) intact."
            ),
            affected_locations=broken_code_locs[:10],
        )
    )

    # 7. URL & footnote preservation
    all_text = "\n".join(b.text for b in blocks)
    url_count = len(re.findall(r"https?://[^\s\)\]>]+", all_text))
    footnote_count = len(re.findall(r"\[\^\d+\]|\[\d+\]", all_text))
    checks.append(
        QualityCheckItem(
            check_id="urls_footnotes",
            label="URLs & footnote markers",
            status="pass",
            detail=f"Preserved {url_count} URL(s) and {footnote_count} reference/footnote marker(s).",
            metric_value=float(url_count + footnote_count),
        )
    )

    # 8. Internal duplicate paragraphs
    para_texts = [re.sub(r"\s+", " ", b.text.strip().lower()) for b in blocks if b.type == BlockType.PARAGRAPH and len(b.text.strip()) >= 40]
    counts = Counter(para_texts)
    dup_paras = sum(c - 1 for c in counts.values() if c > 1)
    checks.append(
        QualityCheckItem(
            check_id="duplicate_paragraphs",
            label="Repeated paragraphs within source",
            status="warn" if dup_paras > 0 else "pass",
            detail=(
                f"Detected {dup_paras} repeated paragraph(s); deduplication recommended."
                if dup_paras > 0
                else "No duplicate paragraphs found inside this source."
            ),
            metric_value=float(dup_paras),
        )
    )

    # 9. Garbled / mojibake / replacement character check
    total_chars = max(1, len(all_text))
    bad_chars = len(re.findall(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]", all_text))
    garbled_ratio = round(bad_chars / total_chars, 5)
    checks.append(
        QualityCheckItem(
            check_id="garbled_text",
            label="Encoding & garbled character check",
            status="fail" if garbled_ratio > 0.02 else ("warn" if bad_chars > 0 else "pass"),
            detail=(
                f"Detected {bad_chars} control/replacement character(s) ({garbled_ratio * 100:.2f}%)."
                if bad_chars > 0
                else "Clean UTF-8 text with zero replacement/mojibake characters."
            ),
            metric_value=garbled_ratio,
        )
    )

    # 10. Provenance completeness
    missing_prov = [b.block_id for b in blocks if not b.provenance.source_id]
    prov_pct = round((len(blocks) - len(missing_prov)) / max(1, len(blocks)) * 100.0, 1)
    checks.append(
        QualityCheckItem(
            check_id="provenance_coverage",
            label="Source provenance coverage",
            status="pass" if not missing_prov else "fail",
            detail=f"{prov_pct}% of blocks carry full source provenance metadata.",
            metric_value=prov_pct,
        )
    )

    return ExtractionQualityReport(
        source_id=source.source_id,
        source_title=source.title,
        parser_used=source.parser_used,
        total_blocks=len(blocks),
        total_pages=total_pages,
        empty_pages=empty_pages,
        headings_count=len(headings),
        tables_count=len(tables),
        broken_tables_count=len(broken_table_locs),
        code_blocks_count=len(code_blocks),
        images_count=len(images),
        duplicate_paragraphs_count=dup_paras,
        garbled_ratio=garbled_ratio,
        ocr_status=ocr_status,
        checks=checks,
    )
