"""Unified Content IR, Provenance, and Domain Models for AI Context Workbench."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel as _PydanticBaseModel, Field


class BaseModel(_PydanticBaseModel):
    """Dual-compatible Pydantic v1 / v2 BaseModel."""

    if not hasattr(_PydanticBaseModel, "model_dump"):
        def model_dump(self, *args, **kwargs):
            return self.dict(*args, **kwargs)

    if not hasattr(_PydanticBaseModel, "model_copy"):
        def model_copy(self, *args, **kwargs):
            return self.copy(*args, **kwargs)



def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


class SourceType(str, Enum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    CSV = "csv"
    JSON = "json"
    MARKDOWN = "markdown"
    HTML = "html"
    URL = "url"
    YOUTUBE = "youtube"
    CODE_REPO = "code_repo"
    IMAGE = "image"
    TEXT = "text"
    FOLDER = "folder"
    EMAIL = "email"
    EPUB = "epub"
    RTF = "rtf"
    JSONL = "jsonl"
    XML = "xml"
    YAML = "yaml"


class BlockType(str, Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST = "list"
    TABLE = "table"
    CODE = "code"
    IMAGE = "image"
    CAPTION = "caption"
    QUOTE = "quote"
    TRANSCRIPT = "transcript"
    TIMESTAMP = "timestamp"
    METADATA = "metadata"


class Provenance(BaseModel):
    """Exact origin coordinates for every block and chunk."""

    source_id: str
    original_uri: str = ""
    page: Optional[int] = None
    heading_path: List[str] = Field(default_factory=list)
    sheet_name: Optional[str] = None
    row_range: Optional[str] = None
    col_range: Optional[str] = None
    slide_number: Optional[int] = None
    timestamp_start: Optional[str] = None
    timestamp_end: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    file_path: Optional[str] = None
    bounding_box: Optional[List[float]] = None
    parser_name: str = "native"
    parser_version: str = "1.0.0"
    processed_at: str = Field(default_factory=utc_now_iso)
    content_hash: str = ""

    def format_locator(self) -> str:
        parts: List[str] = []
        if self.file_path:
            parts.append(self.file_path)
        if self.page is not None:
            parts.append(f"p.{self.page}")
        if self.slide_number is not None:
            parts.append(f"slide {self.slide_number}")
        if self.sheet_name:
            parts.append(f"sheet:{self.sheet_name}")
        if self.row_range:
            parts.append(f"rows:{self.row_range}")
        if self.timestamp_start:
            ts = f"{self.timestamp_start}-{self.timestamp_end}" if self.timestamp_end else self.timestamp_start
            parts.append(f"@{ts}")
        if self.line_start is not None:
            lr = f"L{self.line_start}-{self.line_end}" if self.line_end else f"L{self.line_start}"
            parts.append(lr)
        if self.heading_path:
            parts.append(" > ".join(self.heading_path[-2:]))
        return " | ".join(parts) if parts else self.original_uri or self.source_id


class ContentBlock(BaseModel):
    """Atomic unit in the Unified Content Intermediate Representation (IR)."""

    block_id: str = Field(default_factory=lambda: short_id("blk"))
    type: BlockType = BlockType.PARAGRAPH
    text: str = ""
    level: Optional[int] = None
    language: Optional[str] = None
    table_rows: Optional[List[List[str]]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance
    token_estimate: int = 0

    def ensure_hash(self) -> "ContentBlock":
        if not self.provenance.content_hash:
            self.provenance.content_hash = content_sha256(self.text)[:16]
        return self


class SourceRecord(BaseModel):
    """Ingested source document, URL, video, or repository."""

    source_id: str = Field(default_factory=lambda: short_id("src"))
    project_id: str
    source_type: SourceType
    title: str
    original_uri: str = ""
    status: str = "parsed"  # pending, parsed, warning, error
    enabled: bool = True
    locked: bool = False  # locked sources are protected from budget downsampling
    priority: int = 5  # 1 (lowest) - 10 (highest)
    tags: List[str] = Field(default_factory=list)
    parser_used: str = "native"
    parser_version: str = "1.0.0"
    content_hash: str = ""
    source_updated_at: str = "Unknown"
    fetched_at: str = Field(default_factory=utc_now_iso)
    page_count: Optional[int] = None
    token_count: int = 0
    block_count: int = 0
    warnings: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    blocks: List[ContentBlock] = Field(default_factory=list)


class ContextChunk(BaseModel):
    """Structured, citation-backed chunk ready for AI consumption."""

    chunk_id: str = Field(default_factory=lambda: short_id("chk"))
    index: int = 0
    source_id: str
    source_title: str
    source_type: SourceType
    heading_path: List[str] = Field(default_factory=list)
    text: str
    token_count: int = 0
    block_ids: List[str] = Field(default_factory=list)
    provenance: Provenance
    content_hash: str = ""
    is_summary_layer: bool = False
    dedup_sources: List[str] = Field(default_factory=list)


class QualityCheckItem(BaseModel):
    check_id: str
    label: str
    status: str  # pass, warn, fail, info
    detail: str
    affected_locations: List[str] = Field(default_factory=list)
    metric_value: Optional[float] = None


class ExtractionQualityReport(BaseModel):
    source_id: str
    source_title: str
    parser_used: str
    total_blocks: int
    total_pages: Optional[int] = None
    empty_pages: List[int] = Field(default_factory=list)
    headings_count: int = 0
    tables_count: int = 0
    broken_tables_count: int = 0
    code_blocks_count: int = 0
    images_count: int = 0
    duplicate_paragraphs_count: int = 0
    garbled_ratio: float = 0.0
    ocr_status: str = "not_needed"  # not_needed, applied, recommended, low_confidence
    checks: List[QualityCheckItem] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ParserComparisonEntry(BaseModel):
    parser_name: str
    available: bool = True
    duration_ms: float = 0.0
    char_count: int = 0
    block_count: int = 0
    headings_detected: int = 0
    tables_detected: int = 0
    broken_tables: int = 0
    pages_covered: int = 0
    warnings: List[str] = Field(default_factory=list)
    sample_preview: str = ""


class ParserComparisonReport(BaseModel):
    source_uri: str
    source_type: SourceType
    recommended_parser: str
    reason: str
    entries: List[ParserComparisonEntry] = Field(default_factory=list)


class DuplicateGroup(BaseModel):
    group_id: str = Field(default_factory=lambda: short_id("dup"))
    duplicate_type: str  # exact, near, boilerplate, version, overlap
    similarity: float
    canonical_block_id: str
    canonical_source_id: str
    duplicate_block_ids: List[str] = Field(default_factory=list)
    duplicate_source_ids: List[str] = Field(default_factory=list)
    sample_text: str = ""
    action: str = "deduplicate"  # deduplicate, keep_all, merge_citations, keep_latest


class DeduplicationReport(BaseModel):
    total_blocks_scanned: int
    duplicate_groups: List[DuplicateGroup] = Field(default_factory=list)
    removed_block_count: int = 0
    tokens_saved: int = 0
    threshold_used: float = 0.85


class ConflictItem(BaseModel):
    conflict_id: str = Field(default_factory=lambda: short_id("cnf"))
    category: str  # price, numeric_metric, version_parameter, date_discrepancy
    topic: str
    claim_a: str
    source_a_id: str
    source_a_title: str
    source_a_updated: str = "Unknown"
    source_a_locator: str = ""
    claim_b: str
    source_b_id: str
    source_b_title: str
    source_b_updated: str = "Unknown"
    source_b_locator: str = ""
    status: str = "Needs review"


class ModelProfile(BaseModel):
    profile_id: str
    name: str
    family: str  # openai, anthropic, gemini, llama, custom
    context_window: int
    system_reserve: int = 4000
    prompt_reserve: int = 6000
    answer_reserve: int = 10000
    chars_per_token: float = 4.0
    tokenizer_mode: str = "estimated"  # exact, estimated


class TokenBudgetReport(BaseModel):
    profile: ModelProfile
    available_for_sources: int
    current_source_tokens: int
    over_budget_tokens: int
    remaining_tokens: int
    utilization_pct: float
    tokenizer_disclosure: str
    by_source: List[Dict[str, Any]] = Field(default_factory=list)
    by_section: List[Dict[str, Any]] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)


class ProjectVersion(BaseModel):
    version_id: str = Field(default_factory=lambda: short_id("ver"))
    project_id: str
    version_number: int
    label: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    is_active: bool = True
    source_count: int = 0
    chunk_count: int = 0
    total_tokens: int = 0
    source_hashes: Dict[str, str] = Field(default_factory=dict)
    source_titles: Dict[str, str] = Field(default_factory=dict)
    section_hashes: Dict[str, Dict[str, str]] = Field(default_factory=dict)


class VersionDiffReport(BaseModel):
    project_id: str
    from_version: int
    to_version: int
    added_sources: List[Dict[str, str]] = Field(default_factory=list)
    removed_sources: List[Dict[str, str]] = Field(default_factory=list)
    changed_sources: List[Dict[str, Any]] = Field(default_factory=list)
    token_delta: int = 0
    chunk_delta: int = 0
    summary: str = ""


class ContextTestCase(BaseModel):
    case_id: str = Field(default_factory=lambda: short_id("tst"))
    question: str
    expected_keywords: List[str] = Field(default_factory=list)
    expected_source_id: Optional[str] = None
    expected_locator_substring: Optional[str] = None
    should_abstain: bool = False


class ContextTestResult(BaseModel):
    case_id: str
    question: str
    passed: bool
    citation_valid: bool
    matched_source_ids: List[str] = Field(default_factory=list)
    matched_locators: List[str] = Field(default_factory=list)
    found_keywords: List[str] = Field(default_factory=list)
    missing_keywords: List[str] = Field(default_factory=list)
    abstained_correctly: Optional[bool] = None
    model_name: str = "local-deterministic-verifier"
    model_version: str = "1.0.0"
    executed_at: str = Field(default_factory=utc_now_iso)


class ContextPackManifest(BaseModel):
    spec_version: str = "1.0.0"
    pack_id: str = Field(default_factory=lambda: short_id("pack"))
    project_id: str
    project_name: str
    pack_variant: str = "full"  # full, optimized
    target_profile: str = "claude-sonnet-5.5"
    created_at: str = Field(default_factory=utc_now_iso)
    source_count: int = 0
    chunk_count: int = 0
    total_tokens: int = 0
    provenance_coverage_pct: float = 100.0
    redactions_applied: int = 0
    sources: List[Dict[str, Any]] = Field(default_factory=list)


class Project(BaseModel):
    project_id: str = Field(default_factory=lambda: short_id("prj"))
    name: str
    description: str = ""
    target_profile: str = "claude-sonnet-5.5"
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    active_version: int = 0
    source_count: int = 0
    total_tokens: int = 0
