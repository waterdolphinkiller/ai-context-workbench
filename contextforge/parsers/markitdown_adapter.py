"""Microsoft MarkItDown Parser Adapter."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from contextforge.models import SourceType
from contextforge.parsers.base import ParseResult, ParserAdapter, markdown_to_blocks
from contextforge.security import validate_archive_safety

try:
    from markitdown import MarkItDown as _MarkItDown  # type: ignore

    _HAS_MARKITDOWN = True
except Exception:
    _MarkItDown = None
    _HAS_MARKITDOWN = False


class MarkItDownAdapter(ParserAdapter):
    """Lightweight, fast multi-format conversion using Microsoft MarkItDown."""

    name = "markitdown"
    version = "0.1.x"
    supported_types = {
        SourceType.PDF,
        SourceType.DOCX,
        SourceType.XLSX,
        SourceType.PPTX,
        SourceType.HTML,
        SourceType.CSV,
        SourceType.JSON,
        SourceType.MARKDOWN,
        SourceType.TEXT,
    }

    def is_available(self) -> bool:
        return _HAS_MARKITDOWN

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
        if not self.is_available():
            raise RuntimeError("MarkItDown is not installed in this Python environment.")
        if file_path is None:
            raise ValueError("MarkItDownAdapter requires a local file_path.")

        validate_archive_safety(file_path)
        converter = _MarkItDown()
        result = converter.convert(str(file_path))
        md_text = getattr(result, "text_content", None) or getattr(result, "markdown", "") or ""
        title = getattr(result, "title", None) or file_path.stem

        st = source_type or SourceType.TEXT
        blocks = markdown_to_blocks(
            md_text=md_text,
            source_id=source_id,
            original_uri=original_uri or str(file_path),
            parser_name=self.name,
            parser_version=self.version,
            file_path=file_path.name,
        )
        updated_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()
        warnings = []
        if not md_text.strip():
            warnings.append("MarkItDown returned empty text; file may be scanned or image-only.")

        return ParseResult(
            title=title,
            source_type=st,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={"engine": "microsoft/markitdown", "file_size": file_path.stat().st_size},
        )
