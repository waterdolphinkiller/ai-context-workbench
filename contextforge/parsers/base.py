"""Base Parser Adapter interface and Markdown-to-Content-IR converter."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from contextforge.models import BlockType, ContentBlock, Provenance, SourceType, content_sha256


@dataclass
class ParseResult:
    title: str
    source_type: SourceType
    parser_name: str
    parser_version: str
    blocks: List[ContentBlock] = field(default_factory=list)
    page_count: Optional[int] = None
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    source_updated_at: str = "Unknown"


class ParserAdapter(ABC):
    """Abstract base class for all ContextForge parser adapters."""

    name: str = "base"
    version: str = "1.0.0"
    supported_types: set[SourceType] = set()

    def is_available(self) -> bool:
        return True

    def supports(self, source_type: SourceType) -> bool:
        return source_type in self.supported_types

    @abstractmethod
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
        raise NotImplementedError


def markdown_to_blocks(
    md_text: str,
    source_id: str,
    original_uri: str,
    parser_name: str,
    parser_version: str = "1.0.0",
    page: Optional[int] = None,
    file_path: Optional[str] = None,
) -> List[ContentBlock]:
    """Convert Markdown text into structured ContentBlocks while tracking heading_path and provenance."""
    lines = md_text.replace("\r\n", "\n").split("\n")
    blocks: List[ContentBlock] = []
    heading_stack: List[tuple[int, str]] = []
    i = 0
    n = len(lines)

    def current_heading_path() -> List[str]:
        return [h[1] for h in heading_stack]

    def make_prov(line_start: int, line_end: int, text: str) -> Provenance:
        return Provenance(
            source_id=source_id,
            original_uri=original_uri,
            page=page,
            file_path=file_path,
            heading_path=current_heading_path(),
            line_start=line_start,
            line_end=line_end,
            parser_name=parser_name,
            parser_version=parser_version,
            content_hash=content_sha256(text)[:16],
        )

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip() or None
            start_line = i + 1
            code_lines: List[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing fence
            code_text = "\n".join(code_lines)
            blocks.append(
                ContentBlock(
                    type=BlockType.CODE,
                    text=f"```{lang or ''}\n{code_text}\n```",
                    language=lang,
                    provenance=make_prov(start_line, i, code_text),
                )
            )
            continue

        # ATX Heading
        h_match = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if h_match:
            level = len(h_match.group(1))
            title = h_match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            blocks.append(
                ContentBlock(
                    type=BlockType.HEADING,
                    level=level,
                    text=title,
                    provenance=make_prov(i + 1, i + 1, title),
                )
            )
            i += 1
            continue

        # Markdown Table
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", lines[i + 1].strip()):
            start_line = i + 1
            table_lines = [lines[i], lines[i + 1]]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                table_lines.append(lines[i])
                i += 1
            parsed_rows: List[List[str]] = []
            for idx_t, tline in enumerate(table_lines):
                if idx_t == 1:
                    continue  # separator
                cells = [c.strip() for c in tline.strip().strip("|").split("|")]
                parsed_rows.append(cells)
            raw_table = "\n".join(table_lines)
            blocks.append(
                ContentBlock(
                    type=BlockType.TABLE,
                    text=raw_table,
                    table_rows=parsed_rows,
                    provenance=make_prov(start_line, i, raw_table),
                )
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            start_line = i + 1
            q_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            q_text = "\n".join(q_lines)
            blocks.append(
                ContentBlock(
                    type=BlockType.QUOTE,
                    text=q_text,
                    provenance=make_prov(start_line, i, q_text),
                )
            )
            continue

        # List block
        if re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", line):
            start_line = i + 1
            l_lines: List[str] = []
            while i < n and (re.match(r"^(\s*[-*+]|\s*\d+\.)\s+", lines[i]) or (lines[i].startswith("  ") and lines[i].strip())):
                l_lines.append(lines[i])
                i += 1
            l_text = "\n".join(l_lines)
            blocks.append(
                ContentBlock(
                    type=BlockType.LIST,
                    text=l_text,
                    provenance=make_prov(start_line, i, l_text),
                )
            )
            continue

        # Image reference
        img_match = re.match(r"^!\[(.*?)\]\((.*?)\)$", stripped)
        if img_match:
            alt, src = img_match.group(1), img_match.group(2)
            blocks.append(
                ContentBlock(
                    type=BlockType.IMAGE,
                    text=f"![{alt}]({src})",
                    metadata={"alt": alt, "src": src},
                    provenance=make_prov(i + 1, i + 1, stripped),
                )
            )
            i += 1
            continue

        # Paragraph
        start_line = i + 1
        p_lines: List[str] = []
        while i < n and lines[i].strip():
            s_cur = lines[i].strip()
            if (
                s_cur.startswith("```")
                or re.match(r"^#{1,6}\s+", s_cur)
                or s_cur.startswith(">")
                or re.match(r"^([-*+]|\d+\.)\s+", s_cur)
            ):
                break
            p_lines.append(lines[i])
            i += 1
        p_text = "\n".join(p_lines).strip()
        if p_text:
            blocks.append(
                ContentBlock(
                    type=BlockType.PARAGRAPH,
                    text=p_text,
                    provenance=make_prov(start_line, i, p_text),
                )
            )

    return blocks
