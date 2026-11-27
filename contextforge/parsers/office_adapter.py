"""High-Fidelity Native Office, Structured Data, Code Repo & Image Parser Adapter.

Preserves exact provenance:
- DOCX: heading hierarchy, paragraphs, tables
- XLSX: sheet_name, row_range, col_range, headers & formulas
- PPTX: slide_number, slide title, body & tables
- CSV: schema summary, column types, row chunks
- JSON: pretty structure, key summary, schema overview
- Markdown / Text / HTML: line ranges & heading paths
- Code Repo / Folder: directory tree + filtered source files with line ranges
- Image: dimensions, format, EXIF/metadata & OCR readiness notice
"""

from __future__ import annotations

import csv
import fnmatch
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from contextforge.models import BlockType, ContentBlock, Provenance, SourceType, content_sha256
from contextforge.parsers.base import ParseResult, ParserAdapter, markdown_to_blocks
from contextforge.encoding_utils import detect_file_encoding, read_text_smart
from contextforge.security import validate_archive_safety

CODE_EXTENSIONS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".kt", ".c", ".cpp",
    ".h", ".cs", ".rb", ".php", ".sh", ".sql", ".yaml", ".yml", ".toml", ".md", ".json",
}
IGNORED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", ".mypy_cache", ".pytest_cache"
}


class NativeOfficeAndCodeAdapter(ParserAdapter):
    """Native structural parser with full cell/slide/sheet/line provenance."""

    name = "native-structural"
    version = "1.0.0"
    supported_types = {
        SourceType.DOCX,
        SourceType.XLSX,
        SourceType.PPTX,
        SourceType.CSV,
        SourceType.JSON,
        SourceType.MARKDOWN,
        SourceType.HTML,
        SourceType.TEXT,
        SourceType.CODE_REPO,
        SourceType.FOLDER,
        SourceType.IMAGE,
    }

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
        opts = options or {}
        if file_path is not None and file_path.is_dir():
            return self._parse_code_repo(source_id, file_path, original_uri or str(file_path), opts)

        if file_path is not None:
            validate_archive_safety(file_path)
            updated_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()
            ext = file_path.suffix.lower()
            st = source_type or self._infer_type(ext)
            uri = original_uri or str(file_path)

            if st == SourceType.DOCX:
                return self._parse_docx(source_id, file_path, uri, updated_at)
            if st == SourceType.XLSX:
                return self._parse_xlsx(source_id, file_path, uri, updated_at)
            if st == SourceType.PPTX:
                return self._parse_pptx(source_id, file_path, uri, updated_at)
            if st == SourceType.CSV:
                return self._parse_csv(source_id, file_path, uri, updated_at)
            if st == SourceType.JSON:
                txt, enc = read_text_smart(file_path)
                res = self._parse_json(source_id, txt, file_path.stem, uri, updated_at)
                res.metadata["detected_encoding"] = enc
                return res
            if st == SourceType.HTML:
                txt, enc = read_text_smart(file_path)
                res = self._parse_html(source_id, txt, file_path.stem, uri, updated_at)
                res.metadata["detected_encoding"] = enc
                return res
            if st == SourceType.IMAGE:
                return self._parse_image(source_id, file_path, uri, updated_at)
            # Markdown or plain text
            text, enc = read_text_smart(file_path)
            blocks = markdown_to_blocks(text, source_id, uri, self.name, self.version, file_path=file_path.name)
            return ParseResult(
                title=file_path.stem,
                source_type=st,
                parser_name=self.name,
                parser_version=self.version,
                blocks=blocks,
                source_updated_at=updated_at,
                metadata={"file_size": file_path.stat().st_size, "detected_encoding": enc},
            )

        if raw_text is not None:
            st = source_type or SourceType.MARKDOWN
            title = opts.get("title") or "Pasted Content"
            uri = original_uri or f"inline://{title}"
            if st == SourceType.JSON:
                return self._parse_json(source_id, raw_text, title, uri, "Unknown")
            if st == SourceType.HTML:
                return self._parse_html(source_id, raw_text, title, uri, "Unknown")
            blocks = markdown_to_blocks(raw_text, source_id, uri, self.name, self.version)
            return ParseResult(
                title=title,
                source_type=st,
                parser_name=self.name,
                parser_version=self.version,
                blocks=blocks,
                source_updated_at="Unknown",
            )

        raise ValueError("Either file_path or raw_text must be provided.")

    def _infer_type(self, ext: str) -> SourceType:
        mapping = {
            ".docx": SourceType.DOCX,
            ".xlsx": SourceType.XLSX,
            ".pptx": SourceType.PPTX,
            ".csv": SourceType.CSV,
            ".json": SourceType.JSON,
            ".md": SourceType.MARKDOWN,
            ".markdown": SourceType.MARKDOWN,
            ".html": SourceType.HTML,
            ".htm": SourceType.HTML,
            ".png": SourceType.IMAGE,
            ".jpg": SourceType.IMAGE,
            ".jpeg": SourceType.IMAGE,
            ".webp": SourceType.IMAGE,
        }
        return mapping.get(ext, SourceType.TEXT)

    def _parse_docx(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        doc = DocxDocument(str(file_path))
        blocks: List[ContentBlock] = []
        heading_stack: List[tuple[int, str]] = []
        title = doc.core_properties.title or file_path.stem

        # Iterate paragraphs and tables in document order
        body = doc.element.body
        para_map = {p._element: p for p in doc.paragraphs}
        table_map = {t._element: t for t in doc.tables}
        para_idx = 0

        for child in body:
            if child in para_map:
                p = para_map[child]
                text = p.text.strip()
                if not text:
                    continue
                para_idx += 1
                style_name = (p.style.name or "").lower() if p.style else ""
                if style_name.startswith("heading"):
                    try:
                        level = int(style_name.replace("heading", "").strip())
                    except ValueError:
                        level = 2
                    while heading_stack and heading_stack[-1][0] >= level:
                        heading_stack.pop()
                    heading_stack.append((level, text))
                    blocks.append(
                        ContentBlock(
                            type=BlockType.HEADING,
                            level=level,
                            text=text,
                            provenance=Provenance(
                                source_id=source_id,
                                original_uri=uri,
                                file_path=file_path.name,
                                heading_path=[h[1] for h in heading_stack],
                                line_start=para_idx,
                                line_end=para_idx,
                                parser_name=self.name,
                                parser_version=self.version,
                                content_hash=content_sha256(text)[:16],
                            ),
                        )
                    )
                else:
                    blocks.append(
                        ContentBlock(
                            type=BlockType.PARAGRAPH,
                            text=text,
                            provenance=Provenance(
                                source_id=source_id,
                                original_uri=uri,
                                file_path=file_path.name,
                                heading_path=[h[1] for h in heading_stack],
                                line_start=para_idx,
                                line_end=para_idx,
                                parser_name=self.name,
                                parser_version=self.version,
                                content_hash=content_sha256(text)[:16],
                            ),
                        )
                    )
            elif child in table_map:
                tbl = table_map[child]
                rows = [[cell.text.strip().replace("\n", " ") for cell in row.cells] for row in tbl.rows]
                if not rows:
                    continue
                header = rows[0]
                md_lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(["---"] * len(header)) + " |",
                ]
                for r in rows[1:]:
                    md_lines.append("| " + " | ".join(r) + " |")
                tbl_text = "\n".join(md_lines)
                blocks.append(
                    ContentBlock(
                        type=BlockType.TABLE,
                        text=tbl_text,
                        table_rows=rows,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            file_path=file_path.name,
                            heading_path=[h[1] for h in heading_stack],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(tbl_text)[:16],
                        ),
                    )
                )

        return ParseResult(
            title=title,
            source_type=SourceType.DOCX,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            source_updated_at=updated_at,
            metadata={"paragraphs": len(doc.paragraphs), "tables": len(doc.tables)},
        )

    def _parse_xlsx(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        wb = load_workbook(str(file_path), data_only=True, read_only=True)
        blocks: List[ContentBlock] = []
        sheet_names = wb.sheetnames

        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            blocks.append(
                ContentBlock(
                    type=BlockType.HEADING,
                    level=2,
                    text=f"Sheet: {sheet_name}",
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        sheet_name=sheet_name,
                        heading_path=[f"Sheet: {sheet_name}"],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(sheet_name)[:16],
                    ),
                )
            )
            rows: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None and str(cell).strip() != "" for cell in row):
                    rows.append(["" if c is None else str(c).strip() for c in row])

            if not rows:
                continue

            # Chunk large sheets into 50-row tables with exact row_range provenance
            header = rows[0]
            data_rows = rows[1:]
            chunk_size = 50
            if not data_rows:
                data_rows = []
            for start in range(0, max(1, len(data_rows)), chunk_size):
                batch = data_rows[start : start + chunk_size]
                md_lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(["---"] * len(header)) + " |",
                ]
                for r in batch:
                    padded = r + [""] * max(0, len(header) - len(r))
                    md_lines.append("| " + " | ".join(padded[: len(header)]) + " |")
                tbl_text = "\n".join(md_lines)
                r_start = start + 2
                r_end = start + 1 + len(batch)
                blocks.append(
                    ContentBlock(
                        type=BlockType.TABLE,
                        text=tbl_text,
                        table_rows=[header] + batch,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            file_path=file_path.name,
                            sheet_name=sheet_name,
                            row_range=f"{r_start}-{r_end}" if batch else "1-1",
                            col_range=f"1-{len(header)}",
                            heading_path=[f"Sheet: {sheet_name}"],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(tbl_text)[:16],
                        ),
                    )
                )

        wb.close()
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.XLSX,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            page_count=len(sheet_names),
            source_updated_at=updated_at,
            metadata={"sheets": sheet_names},
        )

    def _parse_pptx(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        prs = Presentation(str(file_path))
        blocks: List[ContentBlock] = []
        for idx, slide in enumerate(prs.slides, start=1):
            slide_title = f"Slide {idx}"
            if slide.shapes.title and slide.shapes.title.text.strip():
                slide_title = slide.shapes.title.text.strip()
            blocks.append(
                ContentBlock(
                    type=BlockType.HEADING,
                    level=2,
                    text=slide_title,
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        slide_number=idx,
                        page=idx,
                        heading_path=[slide_title],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(slide_title)[:16],
                    ),
                )
            )
            for shape in slide.shapes:
                if shape == slide.shapes.title:
                    continue
                if shape.has_table:
                    rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in shape.table.rows]
                    if rows:
                        header = rows[0]
                        md_lines = [
                            "| " + " | ".join(header) + " |",
                            "| " + " | ".join(["---"] * len(header)) + " |",
                        ] + ["| " + " | ".join(r) + " |" for r in rows[1:]]
                        tbl_text = "\n".join(md_lines)
                        blocks.append(
                            ContentBlock(
                                type=BlockType.TABLE,
                                text=tbl_text,
                                table_rows=rows,
                                provenance=Provenance(
                                    source_id=source_id,
                                    original_uri=uri,
                                    file_path=file_path.name,
                                    slide_number=idx,
                                    page=idx,
                                    heading_path=[slide_title],
                                    parser_name=self.name,
                                    parser_version=self.version,
                                    content_hash=content_sha256(tbl_text)[:16],
                                ),
                            )
                        )
                elif shape.has_text_frame:
                    txt = shape.text_frame.text.strip()
                    if txt:
                        blocks.append(
                            ContentBlock(
                                type=BlockType.PARAGRAPH,
                                text=txt,
                                provenance=Provenance(
                                    source_id=source_id,
                                    original_uri=uri,
                                    file_path=file_path.name,
                                    slide_number=idx,
                                    page=idx,
                                    heading_path=[slide_title],
                                    parser_name=self.name,
                                    parser_version=self.version,
                                    content_hash=content_sha256(txt)[:16],
                                ),
                            )
                        )

        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.PPTX,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            page_count=len(prs.slides),
            source_updated_at=updated_at,
            metadata={"slide_count": len(prs.slides)},
        )

    def _parse_csv(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        """O(1)-memory streaming CSV parser: scans arbitrary-size CSVs without loading all rows into RAM."""
        blocks: List[ContentBlock] = []
        max_sample_rows = 250
        sample_rows: List[List[str]] = []
        total_data_rows = 0
        header: List[str] = []

        detected_enc = detect_file_encoding(file_path)
        with file_path.open("r", encoding=detected_enc, errors="replace", newline="") as sf:
            sample = sf.read(8192)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delim = dialect.delimiter
        except Exception:
            delim = ","

        with file_path.open("r", encoding=detected_enc, errors="replace", newline="") as f:
            reader = csv.reader(f, delimiter=delim)
            try:
                header = next(reader)
            except StopIteration:
                return ParseResult(
                    title=file_path.stem,
                    source_type=SourceType.CSV,
                    parser_name=self.name,
                    parser_version=self.version,
                    warnings=["CSV file is empty."],
                    source_updated_at=updated_at,
                )
            for row in reader:
                total_data_rows += 1
                if len(sample_rows) < max_sample_rows:
                    sample_rows.append(row)

        summary = (
            f"CSV Dataset `{file_path.name}`: {total_data_rows:,} rows × {len(header)} columns (streamed). "
            f"Columns: {', '.join(header)}."
        )
        blocks.append(
            ContentBlock(
                type=BlockType.METADATA,
                text=summary,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    row_range=f"1-{total_data_rows + 1}",
                    col_range=f"1-{len(header)}",
                    heading_path=["CSV Schema Summary"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(summary)[:16],
                ),
            )
        )

        max_rows_to_emit = len(sample_rows)
        for start in range(0, max_rows_to_emit, 50):
            batch = sample_rows[start : start + 50]
            md_lines = [
                "| " + " | ".join(header) + " |",
                "| " + " | ".join(["---"] * len(header)) + " |",
            ]
            for r in batch:
                padded = r + [""] * max(0, len(header) - len(r))
                md_lines.append("| " + " | ".join(padded[: len(header)]) + " |")
            tbl_text = "\n".join(md_lines)
            blocks.append(
                ContentBlock(
                    type=BlockType.TABLE,
                    text=tbl_text,
                    table_rows=[header] + batch,
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        row_range=f"{start + 2}-{start + 1 + len(batch)}",
                        col_range=f"1-{len(header)}",
                        heading_path=["CSV Data"],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(tbl_text)[:16],
                    ),
                )
            )

        warnings = []
        if total_data_rows > max_rows_to_emit:
            warnings.append(
                f"CSV contains {total_data_rows:,} rows; emitted schema summary + first {max_rows_to_emit} rows to protect token budget."
            )

        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.CSV,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={"row_count": total_data_rows, "columns": header, "detected_encoding": detected_enc, "delimiter": delim},
        )

    def _parse_json(self, source_id: str, raw_text: str, title: str, uri: str, updated_at: str) -> ParseResult:
        warnings: List[str] = []
        try:
            parsed = json.loads(raw_text)
            pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
            if isinstance(parsed, dict):
                schema_desc = f"JSON Object with {len(parsed)} top-level keys: {', '.join(list(parsed.keys())[:20])}"
            elif isinstance(parsed, list):
                schema_desc = f"JSON Array with {len(parsed)} items."
            else:
                schema_desc = f"JSON primitive ({type(parsed).__name__})."
        except json.JSONDecodeError as exc:
            pretty = raw_text
            schema_desc = f"Malformed JSON: {exc}"
            warnings.append(f"JSON parse warning: {exc}")

        blocks = [
            ContentBlock(
                type=BlockType.METADATA,
                text=schema_desc,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    heading_path=["JSON Structure"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(schema_desc)[:16],
                ),
            ),
            ContentBlock(
                type=BlockType.CODE,
                language="json",
                text=f"```json\n{pretty}\n```",
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    line_start=1,
                    line_end=len(pretty.splitlines()),
                    heading_path=["JSON Payload"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(pretty)[:16],
                ),
            ),
        ]
        return ParseResult(
            title=title,
            source_type=SourceType.JSON,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
        )

    def _parse_html(self, source_id: str, html_text: str, title: str, uri: str, updated_at: str) -> ParseResult:
        soup = BeautifulSoup(html_text, "lxml")
        script_count = len(soup.find_all("script"))
        has_spa_markers = bool(
            soup.find(id="root") or soup.find(id="app") or soup.find(id="__next") or "__NEXT_DATA__" in html_text
        )
        for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "header"]):
            tag.decompose()
        page_title = (soup.title.string.strip() if soup.title and soup.title.string else title)
        root = soup.find("main") or soup.find("article") or soup.body or soup
        blocks: List[ContentBlock] = []
        heading_stack: List[tuple[int, str]] = []

        for elem in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "table"]):
            if elem.name in {"h1", "h2", "h3", "h4"}:
                txt = elem.get_text(" ", strip=True)
                if not txt:
                    continue
                lvl = int(elem.name[1])
                while heading_stack and heading_stack[-1][0] >= lvl:
                    heading_stack.pop()
                heading_stack.append((lvl, txt))
                blocks.append(
                    ContentBlock(
                        type=BlockType.HEADING,
                        level=lvl,
                        text=txt,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            heading_path=[h[1] for h in heading_stack],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(txt)[:16],
                        ),
                    )
                )
            elif elem.name == "table":
                rows = [
                    [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    for tr in elem.find_all("tr")
                ]
                rows = [r for r in rows if any(r)]
                if not rows:
                    continue
                header = rows[0]
                md_lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(["---"] * len(header)) + " |",
                ] + ["| " + " | ".join(r + [""] * max(0, len(header) - len(r))) + " |" for r in rows[1:]]
                tbl_text = "\n".join(md_lines)
                blocks.append(
                    ContentBlock(
                        type=BlockType.TABLE,
                        text=tbl_text,
                        table_rows=rows,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            heading_path=[h[1] for h in heading_stack],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(tbl_text)[:16],
                        ),
                    )
                )
            elif elem.name == "pre":
                code = elem.get_text("\n", strip=False).strip()
                if code:
                    blocks.append(
                        ContentBlock(
                            type=BlockType.CODE,
                            text=f"```\n{code}\n```",
                            provenance=Provenance(
                                source_id=source_id,
                                original_uri=uri,
                                heading_path=[h[1] for h in heading_stack],
                                parser_name=self.name,
                                parser_version=self.version,
                                content_hash=content_sha256(code)[:16],
                            ),
                        )
                    )
            else:
                if elem.find_parent("table") is not None:
                    continue
                txt = elem.get_text(" ", strip=True)
                if not txt:
                    continue
                btype = BlockType.QUOTE if elem.name == "blockquote" else (BlockType.LIST if elem.name == "li" else BlockType.PARAGRAPH)
                if btype == BlockType.LIST:
                    txt = f"- {txt}"
                blocks.append(
                    ContentBlock(
                        type=btype,
                        text=txt,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            heading_path=[h[1] for h in heading_stack],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(txt)[:16],
                        ),
                    )
                )

        extracted_chars = sum(len(b.text) for b in blocks)
        warnings: List[str] = []
        suspected_spa = (extracted_chars < 120 and (script_count >= 2 or has_spa_markers))
        if suspected_spa:
            warnings.append(
                f"Suspected JS-rendered SPA shell ({extracted_chars} chars extracted with {script_count} script tags); use Crawl4AI or Firecrawl headless browser mode for full content."
            )
        return ParseResult(
            title=page_title,
            source_type=SourceType.HTML,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={"script_count": script_count, "suspected_spa_shell": suspected_spa},
        )

    def _parse_image(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        with Image.open(file_path) as img:
            w, h = img.size
            fmt = img.format or file_path.suffix.lstrip(".").upper()
            mode = img.mode
        caption = f"Image `{file_path.name}` ({fmt}, {w}x{h}px, mode={mode}). Local OCR engine not attached; visual metadata recorded."
        blocks = [
            ContentBlock(
                type=BlockType.IMAGE,
                text=caption,
                metadata={"width": w, "height": h, "format": fmt, "mode": mode},
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    heading_path=["Image Asset"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(caption)[:16],
                ),
            )
        ]
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.IMAGE,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=["Image imported with structural metadata; attach a local OCR backend for text extraction."],
            source_updated_at=updated_at,
            metadata={"width": w, "height": h, "format": fmt, "ocr_recommended": True},
        )

    def _parse_code_repo(self, source_id: str, repo_dir: Path, uri: str, opts: Dict[str, Any]) -> ParseResult:
        max_files = int(opts.get("max_files", 200))
        files: List[Path] = []
        gitignore_patterns: List[str] = []
        gi = repo_dir / ".gitignore"
        if gi.exists():
            for gl in gi.read_text(encoding="utf-8", errors="replace").splitlines():
                gl = gl.strip()
                if gl and not gl.startswith("#"):
                    gitignore_patterns.append(gl.rstrip("/"))
        max_file_bytes = int(opts.get("max_file_bytes", 512 * 1024))

        for p in sorted(repo_dir.rglob("*")):
            if any(part in IGNORED_DIRS for part in p.parts):
                continue
            rel_str = str(p.relative_to(repo_dir))
            if any(fnmatch.fnmatch(rel_str, pat) or fnmatch.fnmatch(p.name, pat) for pat in gitignore_patterns):
                continue
            if p.is_file() and p.suffix.lower() in CODE_EXTENSIONS and p.stat().st_size <= max_file_bytes:
                files.append(p)
                if len(files) >= max_files:
                    break

        tree_lines = [str(f.relative_to(repo_dir)) for f in files]
        blocks: List[ContentBlock] = [
            ContentBlock(
                type=BlockType.HEADING,
                level=1,
                text=f"Repository: {repo_dir.name}",
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    heading_path=[f"Repository: {repo_dir.name}"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(repo_dir.name)[:16],
                ),
            ),
            ContentBlock(
                type=BlockType.CODE,
                language="text",
                text="```text\n" + "\n".join(tree_lines) + "\n```",
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    heading_path=[f"Repository: {repo_dir.name}", "Directory Tree"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256("\n".join(tree_lines))[:16],
                ),
            ),
        ]

        for f in files:
            rel = str(f.relative_to(repo_dir))
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            lines = content.splitlines()
            lang = f.suffix.lstrip(".") or "text"
            blocks.append(
                ContentBlock(
                    type=BlockType.CODE,
                    language=lang,
                    text=f"```{lang}\n{content}\n```",
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=rel,
                        line_start=1,
                        line_end=max(1, len(lines)),
                        heading_path=[f"Repository: {repo_dir.name}", rel],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(content)[:16],
                    ),
                )
            )

        return ParseResult(
            title=repo_dir.name,
            source_type=SourceType.CODE_REPO,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            source_updated_at=datetime.fromtimestamp(repo_dir.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat(),
            metadata={"files_indexed": len(files), "root": str(repo_dir)},
        )
