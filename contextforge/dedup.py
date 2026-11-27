"""Innovation 5 (v2.0 Engine): O(N) Context Deduplication Engine.

Uses 64-bit SimHash + 4-band LSH (16-bit buckets) so near-duplicate detection scales
linearly O(N) to 10,000+ blocks instead of O(N^2) pairwise comparison, while verifying
LSH candidates with exact Jaccard similarity against the user's configurable threshold.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Dict, List, Set, Tuple

from contextforge.models import (
    BlockType,
    ContentBlock,
    DeduplicationReport,
    DuplicateGroup,
    SourceRecord,
    content_sha256,
)

BOILERPLATE_PATTERNS = [
    re.compile(r"(?i)^(?:all rights reserved|copyright\s*©|©\s*\d{4})"),
    re.compile(r"(?i)(?:accept all cookies|cookie policy|privacy policy\s*\|\s*terms of service)"),
    re.compile(r"(?i)^(?:skip to (?:main )?content|back to top|table of contents|subscribe to our newsletter)$"),
    re.compile(r"(?i)^(?:home\s*[>|/]\s*|sign in\s*\|\s*sign up|follow us on)"),
]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _shingles(text: str, k: int = 3) -> Set[str]:
    words = re.findall(r"[a-z0-9\u4e00-\u9fff]+", text.lower())
    if len(words) < k:
        return set(words)
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def _simhash64(shingles: Set[str]) -> int:
    """Compute a 64-bit SimHash fingerprint over word shingles."""
    if not shingles:
        return 0
    weights = [0] * 64
    for sh in shingles:
        h = int.from_bytes(hashlib.blake2b(sh.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            if (h >> bit) & 1:
                weights[bit] += 1
            else:
                weights[bit] -= 1
    fp = 0
    for bit in range(64):
        if weights[bit] > 0:
            fp |= 1 << bit
    return fp


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def is_boilerplate(text: str) -> bool:
    s = text.strip()
    if len(s) < 6:
        return False
    return any(p.search(s) for p in BOILERPLATE_PATTERNS)


def deduplicate_sources(
    sources: List[SourceRecord],
    similarity_threshold: float = 0.82,
    policy: str = "keep_latest",  # keep_latest, keep_original, keep_all, merge_citations
    remove_boilerplate: bool = True,
) -> Tuple[List[ContentBlock], DeduplicationReport, Dict[str, List[str]]]:
    """Scan all enabled sources in ~O(N) time and return deduplicated blocks + citation merge map."""
    enabled_sources = [s for s in sources if s.enabled]
    if policy == "keep_latest":
        ordered = sorted(enabled_sources, key=lambda s: (s.source_updated_at, s.fetched_at), reverse=True)
    else:
        ordered = sorted(enabled_sources, key=lambda s: (s.fetched_at, s.source_id))

    all_pairs: List[Tuple[SourceRecord, ContentBlock]] = [
        (src, blk) for src in ordered for blk in src.blocks
    ]

    groups: List[DuplicateGroup] = []
    removed_ids: Set[str] = set()
    merged_citations: Dict[str, List[str]] = {}
    tokens_saved = 0

    # Pass 1: Boilerplate detection — O(N)
    if remove_boilerplate:
        bp_blocks = [(s, b) for s, b in all_pairs if b.type == BlockType.PARAGRAPH and is_boilerplate(b.text)]
        if bp_blocks:
            first_s, first_b = bp_blocks[0]
            dup_b_ids = [b.block_id for _, b in bp_blocks]
            dup_s_ids = sorted({s.source_id for s, _ in bp_blocks})
            groups.append(
                DuplicateGroup(
                    duplicate_type="boilerplate",
                    similarity=1.0,
                    canonical_block_id=first_b.block_id,
                    canonical_source_id=first_s.source_id,
                    duplicate_block_ids=dup_b_ids,
                    duplicate_source_ids=dup_s_ids,
                    sample_text=first_b.text[:160],
                    action="deduplicate" if policy != "keep_all" else "keep_all",
                )
            )
            if policy != "keep_all":
                for _, b in bp_blocks:
                    removed_ids.add(b.block_id)
                    tokens_saved += max(1, len(b.text) // 4)

    # Pass 2: Exact duplicate & cross-source overlap detection — O(N)
    seen_exact: Dict[str, Tuple[SourceRecord, ContentBlock]] = {}
    exact_groups_map: Dict[str, DuplicateGroup] = {}

    for src, blk in all_pairs:
        if blk.block_id in removed_ids or blk.type == BlockType.HEADING:
            continue
        norm = _normalize_text(blk.text)
        if len(norm) < 25:
            continue
        h = content_sha256(norm)
        if h in seen_exact:
            canon_src, canon_blk = seen_exact[h]
            dup_type = "overlap" if canon_src.source_id != src.source_id else "exact"
            if h not in exact_groups_map:
                exact_groups_map[h] = DuplicateGroup(
                    duplicate_type=dup_type,
                    similarity=1.0,
                    canonical_block_id=canon_blk.block_id,
                    canonical_source_id=canon_src.source_id,
                    duplicate_block_ids=[],
                    duplicate_source_ids=[canon_src.source_id],
                    sample_text=canon_blk.text[:160],
                    action=policy,
                )
            grp = exact_groups_map[h]
            grp.duplicate_block_ids.append(blk.block_id)
            if src.source_id not in grp.duplicate_source_ids:
                grp.duplicate_source_ids.append(src.source_id)
            merged_citations.setdefault(canon_blk.block_id, [canon_src.source_id])
            if src.source_id not in merged_citations[canon_blk.block_id]:
                merged_citations[canon_blk.block_id].append(src.source_id)
            if policy != "keep_all":
                removed_ids.add(blk.block_id)
                tokens_saved += max(1, len(blk.text) // 4)
        else:
            seen_exact[h] = (src, blk)

    groups.extend(exact_groups_map.values())

    # Pass 3: Near-duplicate detection via 8-band x 2-hash MinHash LSH — ~O(N) with >99% recall on >=0.80 Jaccard
    if similarity_threshold <= 1.0:
        remaining = [
            (s, b)
            for s, b in all_pairs
            if b.block_id not in removed_ids
            and b.type in {BlockType.PARAGRAPH, BlockType.LIST, BlockType.TRANSCRIPT}
            and len(b.text) >= 60
        ]
        # 16 deterministic linear hash permutations grouped into 8 bands of 2 hashes
        _A = (
            0x27D4EB2D, 0x165667B1, 0x9E3779B1, 0x85EBCA77,
            0xC2B2AE3D, 0x2545F491, 0x4F6CDD1D, 0x1B873593,
            0xCC9E2D51, 0xE6546B64, 0xA24BAED5, 0x9FB21C65,
            0x6C62272E, 0x517CC1B7, 0x3C6EF372, 0xBB67AE85,
        )
        _B = (
            0x12345679, 0x2345678B, 0x3456789D, 0x456789AF,
            0x56789BC1, 0x6789ACD3, 0x789ABDE5, 0x89ABCEF7,
            0x9ABCDEF9, 0xABCDEF0B, 0xBCDEF01D, 0xCDEF012F,
            0xDEF01231, 0xEF012343, 0xF0123455, 0x01234567,
        )
        _MASK = 0xFFFFFFFF

        def _minhash_bands(sh: Set[str]) -> Tuple[int, ...]:
            if not sh:
                return (0,) * 8
            base_hashes = [int.from_bytes(hashlib.blake2b(x.encode("utf-8"), digest_size=4).digest(), "little") for x in sh]
            mins = [min(((h * _A[k] + _B[k]) & _MASK) for h in base_hashes) for k in range(16)]
            return tuple((mins[b * 2] << 32) | mins[b * 2 + 1] for b in range(8))

        band_buckets: List[Dict[int, List[int]]] = [defaultdict(list) for _ in range(8)]
        shingles_list: List[Set[str]] = []
        near_removed: Set[int] = set()
        near_groups: Dict[int, DuplicateGroup] = {}

        for idx, (src, blk) in enumerate(remaining):
            sh = _shingles(blk.text)
            bands = _minhash_bands(sh)
            shingles_list.append(sh)

            candidates: Set[int] = set()
            for band in range(8):
                bkey = bands[band]
                for prev_idx in band_buckets[band].get(bkey, ())[-32:]:
                    if prev_idx not in near_removed:
                        candidates.add(prev_idx)

            matched_canon: int | None = None
            matched_sim = 0.0
            for cand_idx in candidates:
                sim = _jaccard(sh, shingles_list[cand_idx])
                if sim >= similarity_threshold and sim > matched_sim:
                    matched_sim = sim
                    matched_canon = cand_idx

            if matched_canon is not None:
                near_removed.add(idx)
                canon_src, canon_blk = remaining[matched_canon]
                if matched_canon not in near_groups:
                    near_groups[matched_canon] = DuplicateGroup(
                        duplicate_type="near",
                        similarity=round(matched_sim, 3),
                        canonical_block_id=canon_blk.block_id,
                        canonical_source_id=canon_src.source_id,
                        duplicate_block_ids=[],
                        duplicate_source_ids=[canon_src.source_id],
                        sample_text=canon_blk.text[:160],
                        action=policy,
                    )
                grp = near_groups[matched_canon]
                grp.duplicate_block_ids.append(blk.block_id)
                if src.source_id not in grp.duplicate_source_ids:
                    grp.duplicate_source_ids.append(src.source_id)
                merged_citations.setdefault(canon_blk.block_id, [canon_src.source_id])
                if src.source_id not in merged_citations[canon_blk.block_id]:
                    merged_citations[canon_blk.block_id].append(src.source_id)
                if policy != "keep_all":
                    removed_ids.add(blk.block_id)
                    tokens_saved += max(1, len(blk.text) // 4)
            else:
                for band in range(8):
                    band_buckets[band][bands[band]].append(idx)

        groups.extend(near_groups.values())

    kept_blocks = [b for _, b in all_pairs if b.block_id not in removed_ids]
    report = DeduplicationReport(
        total_blocks_scanned=len(all_pairs),
        duplicate_groups=groups,
        removed_block_count=len(removed_ids),
        tokens_saved=tokens_saved,
        threshold_used=similarity_threshold,
    )
    return kept_blocks, report, merged_citations
