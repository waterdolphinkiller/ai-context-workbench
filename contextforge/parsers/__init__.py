"""Parser Adapters and Multi-Parser Intelligence Router."""

from contextforge.parsers.base import ParseResult, ParserAdapter, markdown_to_blocks
from contextforge.parsers.docling_adapter import DoclingAdapter
from contextforge.parsers.markitdown_adapter import MarkItDownAdapter
from contextforge.parsers.office_adapter import NativeOfficeAndCodeAdapter
from contextforge.parsers.router import ParserRouter
from contextforge.parsers.web_adapter import WebExtractorAdapter
from contextforge.parsers.youtube_adapter import YouTubeTranscriptAdapter

__all__ = [
    "ParseResult",
    "ParserAdapter",
    "markdown_to_blocks",
    "MarkItDownAdapter",
    "DoclingAdapter",
    "NativeOfficeAndCodeAdapter",
    "WebExtractorAdapter",
    "YouTubeTranscriptAdapter",
    "ParserRouter",
]
