"""Structural & Hierarchical Chunking Engine with 100% Provenance Preservation."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from contextforge.models import (
    BlockType,
    ContentBlock,
    ContextChunk,
    Provenance,
    SourceRecord,
    content_sha256,
)
from contextforge.tokenizer import estimate_tokens


def _split_oversized_text(text: str, max_tokens: int, profile_id: str, overlap_tokens: int = 40) -> List[str]:
    """Split at natural boundaries when possible, retaining the exact source substrings."""
    def count(value: str) -> int:
        return estimate_tokens(value, profile_id=profile_id)

    if count(text) <= max_tokens:
        return [text]

    parts: List[str] = []
    cursor = start = 0
    while cursor < len(text):
        # Each part must include at least one new character, even with overlap.
        if count(text[start:cursor + 1]) > max_tokens:
            start = cursor
            if count(text[cursor:cursor + 1]) > max_tokens:
                raise ValueError("Token budget cannot fit a single character")

        # Probe locally so a long unbroken string never requires scanning its entire tail.
        end = cursor + 1
        high = min(len(text), cursor + max_tokens)
        while high < len(text) and count(text[start:high]) <= max_tokens:
            end = high
            high = min(len(text), cursor + 2 * (high - cursor))
        while end < high:
            mid = (end + high + 1) // 2
            if count(text[start:mid]) <= max_tokens:
                end = mid
            else:
                high = mid - 1

        if end < len(text):
            # Keep line, sentence and word boundaries without discarding whitespace.
            lower = cursor + (end - cursor) // 2
            for pattern in (r"\n", r"[.!?。！？]", r"\s"):
                boundary = max((m.end() for m in re.finditer(pattern, text[lower:end])), default=0)
                if boundary and count(text[start:lower + boundary]) <= max_tokens:
                    end = lower + boundary
                    break

        parts.append(text[start:end])
        cursor = end
        if cursor == len(text):
            break
        # Reserve most of a small budget for new text, never just the prior tail.
        limit = min(overlap_tokens, max_tokens // 4)
        high = cursor
        while start < high:
            mid = (start + high) // 2
            if count(text[mid:cursor]) <= limit:
                high = mid
            else:
                start = mid + 1
    return parts


def build_structural_chunks(
    sources: List[SourceRecord],
    allowed_block_ids: Optional[set[str]] = None,
    merged_citations: Optional[Dict[str, List[str]]] = None,
    max_chunk_tokens: int = 800,
    profile_id: str = "claude-sonnet-5.5",
    start_index: int = 1,
) -> List[ContextChunk]:
    """Group ContentBlocks into heading-aware, table-preserving ContextChunks with full provenance."""
    chunks: List[ContextChunk] = []
    merged_map = merged_citations or {}
    global_idx = start_index

    for src in sources:
        if not src.enabled:
            continue
        blocks = [
            b for b in src.blocks
            if allowed_block_ids is None or b.block_id in allowed_block_ids
        ]
        if not blocks:
            continue

        cur_blocks: List[ContentBlock] = []
        cur_tokens = 0
        cur_text = ""
        cur_heading_path: List[str] = []

        def flush_chunk(part: Optional[int] = None) -> None:
            nonlocal cur_blocks, cur_tokens, cur_text, global_idx
            if not cur_blocks:
                return
            text = cur_text
            first_prov = cur_blocks[0].provenance
            last_prov = cur_blocks[-1].provenance
            prov = Provenance(
                source_id=src.source_id,
                original_uri=src.original_uri or first_prov.original_uri,
                page=first_prov.page,
                heading_path=list(cur_heading_path or first_prov.heading_path),
                sheet_name=first_prov.sheet_name,
                row_range=first_prov.row_range,
                col_range=first_prov.col_range,
                slide_number=first_prov.slide_number,
                timestamp_start=first_prov.timestamp_start,
                timestamp_end=last_prov.timestamp_end or first_prov.timestamp_end,
                line_start=first_prov.line_start,
                line_end=last_prov.line_end or first_prov.line_end,
                file_path=first_prov.file_path,
                parser_name=src.parser_used,
                parser_version=src.parser_version,
                content_hash=content_sha256(text)[:16],
            )
            supporting_sources: List[str] = []
            for b in cur_blocks:
                for sid in merged_map.get(b.block_id, []):
                    if sid not in supporting_sources:
                        supporting_sources.append(sid)

            chunks.append(
                ContextChunk(
                    chunk_id=f"chunk-{src.source_id[-6:]}-{global_idx:04d}",
                    index=global_idx,
                    source_id=src.source_id,
                    source_title=src.title,
                    source_type=src.source_type,
                    heading_path=prov.heading_path,
                    text=text,
                    token_count=cur_tokens,
                    block_ids=[f"{b.block_id}-p{part}" if part else b.block_id for b in cur_blocks],
                    provenance=prov,
                    content_hash=prov.content_hash,
                    dedup_sources=supporting_sources,
                )
            )
            global_idx += 1
            cur_blocks = []
            cur_tokens = 0
            cur_text = ""

        for blk in blocks:
            rendered = blk.text
            if blk.type == BlockType.HEADING:
                level = min(6, max(1, blk.level or 2))
                rendered = f"{'#' * level} {blk.text}"
                if cur_blocks and (cur_tokens >= max_chunk_tokens // 3 or level <= 2):
                    flush_chunk()
            if not rendered.strip():
                continue

            # A new explicit section starts a new citation even without a heading block.
            path = blk.provenance.heading_path
            if cur_blocks and path and cur_heading_path and path != cur_heading_path:
                flush_chunk()

            blk.token_estimate = estimate_tokens(blk.text, profile_id=profile_id)
            candidate = f"{cur_text}\n\n{rendered}" if cur_blocks else rendered
            candidate_tokens = estimate_tokens(candidate, profile_id=profile_id)
            if cur_blocks and candidate_tokens > max_chunk_tokens:
                flush_chunk()
                candidate = rendered
                candidate_tokens = estimate_tokens(rendered, profile_id=profile_id)

            if blk.type == BlockType.HEADING:
                cur_heading_path = list(path) or [blk.text]
            elif path:
                cur_heading_path = list(path)

            if candidate_tokens > max_chunk_tokens and blk.type != BlockType.TABLE:
                for part, fragment in enumerate(_split_oversized_text(rendered, max_chunk_tokens, profile_id), 1):
                    cur_blocks = [blk]
                    cur_text = fragment
                    cur_tokens = estimate_tokens(fragment, profile_id=profile_id)
                    flush_chunk(part)
                continue

            cur_blocks.append(blk)
            cur_text = candidate
            cur_tokens = candidate_tokens

        flush_chunk()

    return chunks
