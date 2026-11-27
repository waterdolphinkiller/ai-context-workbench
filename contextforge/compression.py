"""Innovation 7: Context Compression Lab.

Supports all 7 non-destructive compression strategies:
1. remove_duplicates — removes exact/near duplicate paragraphs while preserving provenance
2. remove_boilerplate — strips nav/footer/cookie/disclaimer noise (recoverable)
3. structural_chunking — heading-aware chunking preserving hierarchy
4. extract_key_tables — isolates structured tables with exact page/sheet provenance
5. summary_layer — generates deterministic extractive lead-sentence summary layer alongside full pack
6. relevance_filter — filters chunks by user task query while returning filtered-out list
7. hierarchical_context — emits summary layer + on-demand chunk references

CRITICAL RULE: Compression NEVER destroys the Full Source Pack. It produces a separate Optimized Pack.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from contextforge.chunking import build_structural_chunks
from contextforge.dedup import deduplicate_sources
from contextforge.models import BlockType, ContextChunk, SourceRecord
from contextforge.tokenizer import estimate_tokens


def _extractive_summary(text: str, max_sentences: int = 2) -> str:
    sentences = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    kept = [s.strip() for s in sentences if s.strip()][:max_sentences]
    return " ".join(kept) if kept else text[:240]


def run_compression_lab(
    sources: List[SourceRecord],
    strategies: List[str],
    profile_id: str = "claude-sonnet-5.5",
    relevance_query: Optional[str] = None,
    similarity_threshold: float = 0.82,
) -> Dict[str, Any]:
    """Compare Full Source Pack vs Optimized Context Pack under selected strategies."""
    full_chunks = build_structural_chunks(sources, profile_id=profile_id)
    full_tokens = sum(estimate_tokens(c.text, profile_id=profile_id) for c in full_chunks)

    use_dedup = "remove_duplicates" in strategies
    use_boilerplate = "remove_boilerplate" in strategies

    allowed_ids = None
    merged_citations: Dict[str, List[str]] = {}
    dedup_report = None

    if use_dedup or use_boilerplate:
        kept_blocks, dedup_report, merged_citations = deduplicate_sources(
            sources=sources,
            similarity_threshold=similarity_threshold if use_dedup else 1.01,
            policy="keep_latest",
            remove_boilerplate=use_boilerplate,
        )
        allowed_ids = {b.block_id for b in kept_blocks}

    opt_chunks = build_structural_chunks(
        sources=sources,
        allowed_block_ids=allowed_ids,
        merged_citations=merged_citations,
        profile_id=profile_id,
    )

    filtered_out: List[Dict[str, Any]] = []

    if "extract_key_tables" in strategies:
        table_block_ids = {
            b.block_id for s in sources if s.enabled for b in s.blocks if b.type == BlockType.TABLE
        }
        kept_tbl: List[ContextChunk] = []
        for ch in opt_chunks:
            if any(bid in table_block_ids for bid in ch.block_ids):
                kept_tbl.append(ch)
            else:
                filtered_out.append({"chunk_id": ch.chunk_id, "source": ch.source_title, "reason": "non-table"})
        opt_chunks = kept_tbl

    if "relevance_filter" in strategies and relevance_query and relevance_query.strip():
        q_terms = {w.lower() for w in re.findall(r"[a-zA-Z0-9]{2,}", relevance_query)} | {s[i:i+2] for s in re.findall(r"[\u4e00-\u9fff]+", relevance_query) for i in range(max(1, len(s)-1))}
        kept_rel: List[ContextChunk] = []
        for ch in opt_chunks:
            haystack = (ch.text + " " + " ".join(ch.heading_path) + " " + ch.source_title).lower()
            hits = sum(1 for t in q_terms if t in haystack)
            if hits > 0:
                kept_rel.append(ch)
            else:
                filtered_out.append({"chunk_id": ch.chunk_id, "source": ch.source_title, "reason": "low_relevance"})
        opt_chunks = kept_rel

    if "summary_layer" in strategies or "hierarchical_context" in strategies:
        summarized: List[ContextChunk] = []
        for ch in opt_chunks:
            sum_text = _extractive_summary(ch.text, max_sentences=2)
            if "hierarchical_context" in strategies:
                sum_text = f"[Summary of {ch.chunk_id} | {ch.provenance.format_locator()}] {sum_text}"
            copy_ch = ch.model_copy(deep=True)
            copy_ch.text = sum_text
            copy_ch.token_count = estimate_tokens(sum_text, profile_id=profile_id)
            copy_ch.is_summary_layer = True
            summarized.append(copy_ch)
        opt_chunks = summarized

    opt_tokens = sum(estimate_tokens(c.text, profile_id=profile_id) for c in opt_chunks)
    saved_tokens = max(0, full_tokens - opt_tokens)
    savings_pct = round((saved_tokens / full_tokens * 100.0), 2) if full_tokens > 0 else 0.0

    return {
        "strategies_applied": strategies,
        "full_pack_stats": {
            "chunk_count": len(full_chunks),
            "total_tokens": full_tokens,
        },
        "optimized_pack_stats": {
            "chunk_count": len(opt_chunks),
            "total_tokens": opt_tokens,
            "tokens_saved": saved_tokens,
            "savings_pct": savings_pct,
        },
        "filtered_out_count": len(filtered_out),
        "filtered_out_preview": filtered_out[:20],
        "dedup_summary": dedup_report.model_dump() if dedup_report else None,
        "optimized_chunks": opt_chunks,
        "full_chunks": full_chunks,
    }
