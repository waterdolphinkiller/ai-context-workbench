"""Docling & Layout-Aware PDF Parser Adapter.

Uses IBM Docling when installed; otherwise provides a layout-aware, page-indexed PDF parser
backed by pypdf with table heuristic detection, heading recognition, and empty-page / OCR flagging.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pypdf import PdfReader

from contextforge.models import BlockType, ContentBlock, Provenance, SourceType, content_sha256
from contextforge.parsers.base import ParseResult, ParserAdapter, markdown_to_blocks
from contextforge.security import validate_archive_safety

try:
    from docling.document_converter import DocumentConverter as _DoclingConverter  # type: ignore

    _HAS_DOCLING = True
except Exception:
    _DoclingConverter = None
    _HAS_DOCLING = False


class DoclingAdapter(ParserAdapter):
    """High-fidelity layout-aware PDF & document parser (Docling + native page-aware PDF engine)."""

    name = "docling"
    version = "2.0-compat"
    supported_types = {SourceType.PDF, SourceType.DOCX, SourceType.PPTX, SourceType.XLSX, SourceType.HTML}

    def is_available(self) -> bool:
        return True  # Always available via native layout-aware PDF fallback when docling isn't installed

    @property
    def native_docling_installed(self) -> bool:
        return _HAS_DOCLING

    def parse(
        self,
        source_id: str,
        file_path: Optional[Path] = None,
        raw_text: Optional[str] = None,
        url: Optional[str] = None,
        source_type: Optional[SourceType] = None,
        original_uri: str = "",
        options: Optional[Dict[str, Any]] = None,
    ) -> ParseResult:
        if file_path is None:
            raise ValueError("DoclingAdapter requires a local file_path.")
        validate_archive_safety(file_path)

        st = source_type or SourceType.PDF
        updated_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()

        if _HAS_DOCLING and _DoclingConverter is not None:
            converter = _DoclingConverter()
            res = converter.convert(str(file_path))
            md_text = res.document.export_to_markdown()
            blocks = markdown_to_blocks(
                md_text=md_text,
                source_id=source_id,
                original_uri=original_uri or str(file_path),
                parser_name="docling",
                parser_version="docling-native",
                file_path=file_path.name,
            )
            return ParseResult(
                title=file_path.stem,
                source_type=st,
                parser_name="docling",
                parser_version="docling-native",
                blocks=blocks,
                source_updated_at=updated_at,
                metadata={"engine": "ibm/docling"},
            )

        if st != SourceType.PDF:
            raise ValueError(
                f"Docling native package not installed; fallback layout engine handles PDF only (got {st.value})."
            )

        return self._parse_pdf_layout_aware(
            source_id=source_id,
            file_path=file_path,
            original_uri=original_uri or str(file_path),
            updated_at=updated_at,
        )

    def _parse_pdf_layout_aware(
        self,
        source_id: str,
        file_path: Path,
        original_uri: str,
        updated_at: str,
    ) -> ParseResult:
        reader = PdfReader(str(file_path))
        warnings: List[str] = []
        if reader.is_encrypted:
            try:
                dec = reader.decrypt("")
                if not dec:
                    return ParseResult(
                        title=file_path.stem,
                        source_type=SourceType.PDF,
                        parser_name="docling-layout",
                        parser_version=self.version,
                        warnings=["PDF is password-encrypted; supply decryption password to extract content."],
                        source_updated_at=updated_at,
                        metadata={"encrypted": True},
                    )
            except Exception as exc:
                return ParseResult(
                    title=file_path.stem,
                    source_type=SourceType.PDF,
                    parser_name="docling-layout",
                    parser_version=self.version,
                    warnings=[f"PDF decryption failed: {exc}"],
                    source_updated_at=updated_at,
                    metadata={"encrypted": True},
                )

        page_count = len(reader.pages)
        meta_title = ""
        if reader.metadata and getattr(reader.metadata, "title", None):
            meta_title = str(reader.metadata.title).strip()
        title = meta_title or file_path.stem

        # Pre-extract raw page lines so we can detect & strip repeated cross-page headers/footers
        page_lines_list: List[tuple[int, List[str]]] = []
        empty_pages: List[int] = []
        for idx, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception as exc:
                warnings.append(f"Page {idx} extraction error: {exc}")
                empty_pages.append(idx)
                page_lines_list.append((idx, []))
                continue
            cleaned = text.strip()
            if not cleaned:
                empty_pages.append(idx)
                page_lines_list.append((idx, []))
            else:
                page_lines_list.append((idx, [ln.rstrip() for ln in cleaned.splitlines()]))

        def _norm_hf(s: str) -> str:
            return re.sub(r"\d+", "#", re.sub(r"\s+", " ", s.strip().lower()))

        repeated_hf: set[str] = set()
        if page_count >= 3:
            from collections import Counter
            hf_counts: Counter[str] = Counter()
            for _, lns in page_lines_list:
                non_empty = [ln.strip() for ln in lns if ln.strip()]
                if not non_empty:
                    continue
                edge_norms = {_norm_hf(x) for x in ([non_empty[0], non_empty[-1]] if len(non_empty) >= 3 else []) if 3 <= len(x) <= 65}
                for en in edge_norms:
                    hf_counts[en] += 1
            min_pages = max(3, int(page_count * 0.6))
            repeated_hf = {k for k, cnt in hf_counts.items() if cnt >= min_pages}

        headers_footers_stripped = 0
        blocks: List[ContentBlock] = []
        heading_stack: List[str] = []

        for idx, raw_lines_orig in page_lines_list:
            if not raw_lines_orig:
                continue
            raw_lines: List[str] = []
            for pos, ln in enumerate(raw_lines_orig):
                if repeated_hf and len(raw_lines_orig) >= 3 and (pos == 0 or pos == len(raw_lines_orig) - 1) and _norm_hf(ln) in repeated_hf:
                    headers_footers_stripped += 1
                    continue
                raw_lines.append(ln)
            i = 0
            while i < len(raw_lines):
                line = raw_lines[i].strip()
                if not line:
                    i += 1
                    continue

                # Detect pipe-delimited or multi-space tabular rows
                if ("|" in line and line.count("|") >= 2) or re.search(r"\S\s{3,}\S+\s{3,}\S", raw_lines[i]):
                    tbl_rows: List[List[str]] = []
                    tbl_raw: List[str] = []
                    while i < len(raw_lines):
                        cur = raw_lines[i].strip()
                        if not cur:
                            break
                        if "|" in cur and cur.count("|") >= 2:
                            if re.match(r"^[\|\s:-]+$", cur):
                                i += 1
                                continue
                            cells = [c.strip() for c in cur.strip("|").split("|")]
                            tbl_rows.append(cells)
                            tbl_raw.append(cur)
                            i += 1
                        elif re.search(r"\S\s{3,}\S", raw_lines[i]):
                            cells = [c.strip() for c in re.split(r"\s{2,}", cur) if c.strip()]
                            if len(cells) >= 2:
                                tbl_rows.append(cells)
                                tbl_raw.append(" | ".join(cells))
                                i += 1
                            else:
                                break
                        else:
                            break
                    if len(tbl_rows) >= 2:
                        header = tbl_rows[0]
                        md_tbl = [
                            "| " + " | ".join(header) + " |",
                            "| " + " | ".join(["---"] * len(header)) + " |",
                        ]
                        for r in tbl_rows[1:]:
                            padded = r + [""] * max(0, len(header) - len(r))
                            md_tbl.append("| " + " | ".join(padded[: len(header)]) + " |")
                        tbl_text = "\n".join(md_tbl)
                        blocks.append(
                            ContentBlock(
                                type=BlockType.TABLE,
                                text=tbl_text,
                                table_rows=tbl_rows,
                                provenance=Provenance(
                                    source_id=source_id,
                                    original_uri=original_uri,
                                    page=idx,
                                    file_path=file_path.name,
                                    heading_path=list(heading_stack[-3:]),
                                    parser_name="docling-layout",
                                    parser_version=self.version,
                                    content_hash=content_sha256(tbl_text)[:16],
                                ),
                            )
                        )
                        continue
                    elif tbl_raw:
                        # Single line, fall through as paragraph
                        p_text = " ".join(tbl_raw)
                        blocks.append(
                            ContentBlock(
                                type=BlockType.PARAGRAPH,
                                text=p_text,
                                provenance=Provenance(
                                    source_id=source_id,
                                    original_uri=original_uri,
                                    page=idx,
                                    file_path=file_path.name,
                                    heading_path=list(heading_stack[-3:]),
                                    parser_name="docling-layout",
                                    parser_version=self.version,
                                    content_hash=content_sha256(p_text)[:16],
                                ),
                            )
                        )
                        continue

                # Heading heuristic: numbered section (1.2 Title), ALL CAPS short title, or Markdown #
                is_heading = (
                    re.match(r"^#{1,4}\s+.+", line)
                    or (re.match(r"^\d+(\.\d+)*\.?\s+[A-Z].{2,70}$", line) and not line.endswith("."))
                    or (line.isupper() and 4 <= len(line) <= 65 and any(c.isalpha() for c in line))
                )
                if is_heading:
                    h_text = re.sub(r"^#{1,6}\s+", "", line).strip()
                    level = 1 if line.isupper() else 2
                    if level == 1:
                        heading_stack = [h_text]
                    else:
                        heading_stack = heading_stack[:1] + [h_text]
                    blocks.append(
                        ContentBlock(
                            type=BlockType.HEADING,
                            level=level,
                            text=h_text,
                            provenance=Provenance(
                                source_id=source_id,
                                original_uri=original_uri,
                                page=idx,
                                file_path=file_path.name,
                                heading_path=list(heading_stack),
                                parser_name="docling-layout",
                                parser_version=self.version,
                                content_hash=content_sha256(h_text)[:16],
                            ),
                        )
                    )
                    i += 1
                    continue

                # Accumulate paragraph lines until blank or next heading/table
                p_lines = [line]
                i += 1
                while i < len(raw_lines):
                    nxt = raw_lines[i].strip()
                    if not nxt:
                        break
                    if (
                        ("|" in nxt and nxt.count("|") >= 2)
                        or re.match(r"^#{1,4}\s+", nxt)
                        or (re.match(r"^\d+(\.\d+)*\.?\s+[A-Z].{2,70}$", nxt) and not nxt.endswith("."))
                        or (nxt.isupper() and 4 <= len(nxt) <= 65 and any(c.isalpha() for c in nxt))
                    ):
                        break
                    p_lines.append(nxt)
                    i += 1

                p_text = " ".join(p_lines).strip()
                blocks.append(
                    ContentBlock(
                        type=BlockType.PARAGRAPH,
                        text=p_text,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=original_uri,
                            page=idx,
                            file_path=file_path.name,
                            heading_path=list(heading_stack[-3:]),
                            parser_name="docling-layout",
                            parser_version=self.version,
                            content_hash=content_sha256(p_text)[:16],
                        ),
                    )
                )

        if empty_pages:
            warnings.append(
                f"Detected {len(empty_pages)} empty/scanned page(s): {empty_pages[:10]}. OCR recommended."
            )

        return ParseResult(
            title=title,
            source_type=SourceType.PDF,
            parser_name="docling-layout",
            parser_version=self.version,
            blocks=blocks,
            page_count=page_count,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={
                "engine": "docling-layout-pypdf",
                "empty_pages": empty_pages,
                "ocr_recommended": len(empty_pages) > 0,
                "headers_footers_stripped": headers_footers_stripped,
                "file_size": file_path.stat().st_size,
            },
        )
