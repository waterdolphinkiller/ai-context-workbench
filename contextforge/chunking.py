"""Structural & Hierarchical Chunking Engine with 100% Provenance Preservation."""

from __future__ import annotations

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

import re


def _split_oversized_text(text: str, max_tokens: int, profile_id: str, overlap_tokens: int = 40) -> List[str]:
    """Recursively split an oversized single block on lines -> sentences -> words while preserving overlap."""
    if estimate_tokens(text, profile_id=profile_id) <= max_tokens:
        return [text]
    # Try splitting by lines first (ideal for code blocks), then sentences (EN + ZH)
    units = [u for u in text.splitlines() if u.strip()]
    joiner = "\n"
    if len(units) <= 1 or max(estimate_tokens(u, profile_id=profile_id) for u in units) > max_tokens:
        units = [u.strip() for u in re.split(r"(?<=[.!?。！？])\s+", text.strip()) if u.strip()]
        joiner = " "
    if len(units) <= 1 or max(estimate_tokens(u, profile_id=profile_id) for u in units) > max_tokens:
        # Fallback to word/char slices
        words = text.split()
        if len(words) > 1:
            units = words
            joiner = " "
        else:
            step = max(200, int(max_tokens * 2.5))
            return [text[i : i + step] for i in range(0, len(text), max(1, step - 80))]

    parts: List[str] = []
    cur: List[str] = []
    cur_tok = 0
    for u in units:
        ut = estimate_tokens(u, profile_id=profile_id)
        if cur and cur_tok + ut > max_tokens:
            parts.append(joiner.join(cur))
            # Retain tail overlap
            overlap: List[str] = []
            ov_tok = 0
            for prev in reversed(cur):
                pt = estimate_tokens(prev, profile_id=profile_id)
                if ov_tok + pt > overlap_tokens:
                    break
                overlap.insert(0, prev)
                ov_tok += pt
            cur = overlap
            cur_tok = ov_tok
        cur.append(u)
        cur_tok += ut
    if cur:
        parts.append(joiner.join(cur))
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
        cur_heading_path: List[str] = []

        def flush_chunk() -> None:
            nonlocal cur_blocks, cur_tokens, global_idx
            if not cur_blocks:
                return
            lines: List[str] = []
            for b in cur_blocks:
                if b.type == BlockType.HEADING:
                    lvl = min(6, max(1, b.level or 2))
                    lines.append(f"{'#' * lvl} {b.text}")
                else:
                    lines.append(b.text)
            text = "\n\n".join(lines).strip()
            if not text:
                cur_blocks = []
                cur_tokens = 0
                return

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

            tok = estimate_tokens(text, profile_id=profile_id)
            chunks.append(
                ContextChunk(
                    chunk_id=f"chunk-{src.source_id[-6:]}-{global_idx:04d}",
                    index=global_idx,
                    source_id=src.source_id,
                    source_title=src.title,
                    source_type=src.source_type,
                    heading_path=prov.heading_path,
                    text=text,
                    token_count=tok,
                    block_ids=[b.block_id for b in cur_blocks],
                    provenance=prov,
                    content_hash=prov.content_hash,
                    dedup_sources=supporting_sources,
                )
            )
            global_idx += 1
            cur_blocks = []
            cur_tokens = 0

        expanded_blocks: List[ContentBlock] = []
        for orig_blk in blocks:
            if estimate_tokens(orig_blk.text, profile_id=profile_id) > max_chunk_tokens and orig_blk.type != BlockType.TABLE:
                sub_texts = _split_oversized_text(orig_blk.text, max_tokens=max_chunk_tokens, profile_id=profile_id)
                for sub_i, stxt in enumerate(sub_texts):
                    sub_b = orig_blk.model_copy(deep=True)
                    sub_b.block_id = f"{orig_blk.block_id}-p{sub_i + 1}"
                    sub_b.text = stxt
                    expanded_blocks.append(sub_b)
            else:
                expanded_blocks.append(orig_blk)

        for blk in expanded_blocks:
            blk_tok = estimate_tokens(blk.text, profile_id=profile_id)
            blk.token_estimate = blk_tok

            # Flush on new top-level/major heading if we already have content
            if blk.type == BlockType.HEADING:
                if cur_blocks and (cur_tokens >= max_chunk_tokens // 3 or (blk.level or 2) <= 2):
                    flush_chunk()
                cur_heading_path = list(blk.provenance.heading_path) or [blk.text]
                cur_blocks.append(blk)
                cur_tokens += blk_tok
                continue

            # Keep tables and code blocks atomic where possible
            if cur_blocks and (cur_tokens + blk_tok > max_chunk_tokens):
                flush_chunk()

            if blk.provenance.heading_path and not cur_heading_path:
                cur_heading_path = list(blk.provenance.heading_path)
            cur_blocks.append(blk)
            cur_tokens += blk_tok

        flush_chunk()

    return chunks
