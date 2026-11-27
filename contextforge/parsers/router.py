"""Multi-Parser Intelligence Router & Side-by-Side Parser Comparison."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from contextforge.models import (
    BlockType,
    ParserComparisonEntry,
    ParserComparisonReport,
    SourceType,
)
from contextforge.parsers.base import ParseResult, ParserAdapter
from contextforge.security import SecurityViolationError
from contextforge.parsers.docling_adapter import DoclingAdapter
from contextforge.parsers.extended_formats_adapter import ExtendedFormatsAdapter
from contextforge.parsers.github_adapter import GitHubRepoAdapter
from contextforge.parsers.markitdown_adapter import MarkItDownAdapter
from contextforge.parsers.office_adapter import NativeOfficeAndCodeAdapter
from contextforge.parsers.web_adapter import WebExtractorAdapter
from contextforge.parsers.youtube_adapter import YouTubeTranscriptAdapter
from contextforge.registry import default_registry


class ParserRouter:
    """Routes sources to the optimal parser adapter based on source type, layout, and user mode."""

    def __init__(self) -> None:
        self.markitdown = MarkItDownAdapter()
        self.docling = DoclingAdapter()
        self.native = NativeOfficeAndCodeAdapter()
        self.web = WebExtractorAdapter()
        self.youtube = YouTubeTranscriptAdapter()
        self.extended = ExtendedFormatsAdapter()
        self.github = GitHubRepoAdapter()

        self.adapters: Dict[str, ParserAdapter] = {
            "markitdown": self.markitdown,
            "docling": self.docling,
            "native-structural": self.native,
            "web-extractor": self.web,
            "youtube-transcript": self.youtube,
            "extended-native": self.extended,
            "github-repo": self.github,
        }
        for k, v in self.adapters.items():
            default_registry.register_parser(k, v)
        default_registry.discover_entry_points()
        for k in default_registry.list_plugins()["parsers"]:
            if k not in self.adapters:
                self.adapters[k] = default_registry.get_parser(k)

    def infer_source_type(
        self,
        file_path: Optional[Path] = None,
        url: Optional[str] = None,
        explicit_type: Optional[SourceType] = None,
    ) -> SourceType:
        if explicit_type is not None:
            return explicit_type
        if url:
            low = url.lower()
            if "youtube.com" in low or "youtu.be" in low:
                return SourceType.YOUTUBE
            if "github.com/" in low:
                return SourceType.CODE_REPO
            return SourceType.URL
        if file_path is not None:
            if file_path.is_dir():
                return SourceType.CODE_REPO
            ext = file_path.suffix.lower()
            ext_map = {
                ".pdf": SourceType.PDF,
                ".docx": SourceType.DOCX,
                ".xlsx": SourceType.XLSX,
                ".pptx": SourceType.PPTX,
                ".csv": SourceType.CSV,
                ".tsv": SourceType.CSV,
                ".eml": SourceType.EMAIL,
                ".mbox": SourceType.EMAIL,
                ".epub": SourceType.EPUB,
                ".rtf": SourceType.RTF,
                ".jsonl": SourceType.JSONL,
                ".ndjson": SourceType.JSONL,
                ".xml": SourceType.XML,
                ".yaml": SourceType.YAML,
                ".yml": SourceType.YAML,
                ".json": SourceType.JSON,
                ".md": SourceType.MARKDOWN,
                ".markdown": SourceType.MARKDOWN,
                ".html": SourceType.HTML,
                ".htm": SourceType.HTML,
                ".vtt": SourceType.YOUTUBE,
                ".srt": SourceType.YOUTUBE,
                ".png": SourceType.IMAGE,
                ".jpg": SourceType.IMAGE,
                ".jpeg": SourceType.IMAGE,
                ".webp": SourceType.IMAGE,
            }
            return ext_map.get(ext, SourceType.TEXT)
        return SourceType.MARKDOWN

    def select_adapter(self, source_type: SourceType, mode: str = "auto", url: Optional[str] = None) -> ParserAdapter:
        if mode in self.adapters:
            adapter = self.adapters[mode]
            if adapter.is_available() and adapter.supports(source_type):
                return adapter

        if source_type == SourceType.CODE_REPO and url and "github.com/" in url.lower():
            return self.github
        if source_type == SourceType.URL:
            return self.web
        if source_type == SourceType.YOUTUBE:
            return self.youtube
        if source_type in self.extended.supported_types:
            return self.extended
        if source_type == SourceType.PDF:
            if mode == "fast" and self.markitdown.is_available():
                return self.markitdown
            # Default for PDF is layout-aware Docling adapter (preserves page numbers & tables)
            return self.docling
        if source_type in {
            SourceType.DOCX,
            SourceType.XLSX,
            SourceType.PPTX,
            SourceType.CSV,
            SourceType.JSON,
            SourceType.CODE_REPO,
            SourceType.FOLDER,
            SourceType.IMAGE,
        }:
            if mode == "fast" and self.markitdown.is_available() and self.markitdown.supports(source_type):
                return self.markitdown
            return self.native
        return self.native

    def parse(
        self,
        source_id: str,
        file_path: Optional[Path] = None,
        raw_text: Optional[str] = None,
        url: Optional[str] = None,
        source_type: Optional[SourceType] = None,
        original_uri: str = "",
        mode: str = "auto",
        options: Optional[Dict[str, Any]] = None,
    ) -> ParseResult:
        st = self.infer_source_type(file_path=file_path, url=url, explicit_type=source_type)
        adapter = self.select_adapter(st, mode=mode, url=url)
        try:
            return adapter.parse(
                source_id=source_id,
                file_path=file_path,
                raw_text=raw_text,
                url=url,
                source_type=st,
                original_uri=original_uri,
                options=options,
            )
        except (SecurityViolationError, FileNotFoundError):
            raise
        except Exception as exc:
            # Never crash on corrupted/truncated local files; return transparent diagnostic ParseResult
            if file_path is not None and url is None:
                return ParseResult(
                    title=file_path.stem,
                    source_type=st,
                    parser_name=adapter.name,
                    parser_version=adapter.version,
                    blocks=[],
                    warnings=[f"Corrupted or unreadable {st.value} file: {type(exc).__name__}: {exc}"],
                    metadata={"corrupted_file": True, "error_type": type(exc).__name__},
                )
            raise

    def compare_parsers(
        self,
        file_path: Path,
        source_type: Optional[SourceType] = None,
    ) -> ParserComparisonReport:
        """Run multiple compatible parsers on the same file and report objective extraction metrics."""
        st = self.infer_source_type(file_path=file_path, explicit_type=source_type)
        candidates: List[ParserAdapter] = []
        for adapter in (self.docling, self.markitdown, self.native):
            if adapter.supports(st):
                candidates.append(adapter)

        entries: List[ParserComparisonEntry] = []
        for adapter in candidates:
            if not adapter.is_available():
                entries.append(ParserComparisonEntry(parser_name=adapter.name, available=False))
                continue
            t0 = time.perf_counter()
            try:
                res = adapter.parse(source_id="cmp-tmp", file_path=file_path, source_type=st)
                dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                char_count = sum(len(b.text) for b in res.blocks)
                headings = sum(1 for b in res.blocks if b.type == BlockType.HEADING)
                tables = [b for b in res.blocks if b.type == BlockType.TABLE]
                broken_tables = 0
                for tb in tables:
                    if tb.table_rows:
                        col_counts = {len(r) for r in tb.table_rows}
                        if len(col_counts) > 1:
                            broken_tables += 1
                pages = len({b.provenance.page for b in res.blocks if b.provenance.page is not None})
                preview = "\n".join(b.text for b in res.blocks[:4])[:400]
                entries.append(
                    ParserComparisonEntry(
                        parser_name=res.parser_name,
                        available=True,
                        duration_ms=dt_ms,
                        char_count=char_count,
                        block_count=len(res.blocks),
                        headings_detected=headings,
                        tables_detected=len(tables),
                        broken_tables=broken_tables,
                        pages_covered=pages or (res.page_count or 0),
                        warnings=res.warnings,
                        sample_preview=preview,
                    )
                )
            except Exception as exc:
                entries.append(
                    ParserComparisonEntry(
                        parser_name=adapter.name,
                        available=False,
                        warnings=[str(exc)],
                    )
                )

        # Recommend parser deterministically by structure preservation (tables + pages + headings - broken tables)
        available_entries = [e for e in entries if e.available and e.block_count > 0]
        if not available_entries:
            rec = entries[0].parser_name if entries else "native-structural"
            reason = "Default fallback parser selected."
        else:
            best = max(
                available_entries,
                key=lambda e: (e.tables_detected * 5 - e.broken_tables * 4 + e.pages_covered * 2 + e.headings_detected, e.char_count),
            )
            rec = best.parser_name
            reason = (
                f"Preserved {best.tables_detected} table(s), {best.headings_detected} heading(s), "
                f"and {best.pages_covered} page/sheet mapping(s) in {best.duration_ms}ms."
            )

        return ParserComparisonReport(
            source_uri=str(file_path),
            source_type=st,
            recommended_parser=rec,
            reason=reason,
            entries=entries,
        )
