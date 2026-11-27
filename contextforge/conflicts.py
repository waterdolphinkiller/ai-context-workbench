"""Innovation 8: Contradiction & Version Detector.

Identifies potential conflicts across multiple sources (pricing changes, numeric KPIs,
API/parameter version mismatches) and surfaces both sources with exact timestamps.
Never decides which source is "truth" — marks as 'Needs review' and shows 'Unknown'
when source update metadata is absent.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, List, Tuple

from contextforge.models import ConflictItem, SourceRecord

# Matches structured key-value style claims like "Price: $49", "Pro plan costs $59", "timeout = 30s", "version 2.1"
CLAIM_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    (
        "price",
        re.compile(
            r"(?i)\b([a-z][a-z0-9 _-]{2,28}?(?:price|pricing|plan|fee|cost|subscription|tier))\s*(?:is|at|:|=|costs?)?\s*((?:\$|€|£|¥|￥|USD\s*|RMB\s*|CNY\s*)[0-9][0-9,]*(?:\.[0-9]{1,2})?(?:/[a-z]+)?)"
        ),
    ),
    (
        "price",
        re.compile(
            r"([\u4e00-\u9fffA-Za-z0-9]{0,10}(?:售价|定价|价格|月费|年费|套餐价|费用))\s*(?:为|是|：|:|=)?\s*((?:¥|￥|\$|€|£|RMB|CNY|USD)?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?(?:\s*(?:元|万|亿|美元|欧元)?(?:/[月年次])?))"
        ),
    ),
    (
        "numeric_metric",
        re.compile(
            r"(?i)\b(revenue|arr|mrr|retention|refund window|sla|uptime|rate limit|max tokens?|context window)\s*(?:is|of|:|=)?\s*([0-9][0-9,]*(?:\.[0-9]+)?(?:\s*(?:%|days?|hours?|ms|s|k|m|b|req/min|tokens?))?)"
        ),
    ),
    (
        "numeric_metric",
        re.compile(
            r"(营收|收入|退款期限|退款窗口|响应时间|准确率|限流|默认超时)\s*(?:为|是|：|:|=)?\s*([0-9][0-9,]*(?:\.[0-9]+)?\s*(?:%|天|小时|分钟|秒|毫秒|ms|万|亿|次/分)?)"
        ),
    ),
    (
        "version_parameter",
        re.compile(
            r"(?i)\b(api version|sdk version|default timeout|max retries|port)\s*(?:is|:|=)?\s*(v?[0-9]+(?:\.[0-9]+)*[a-z]?)"
        ),
    ),
]


def _normalize_topic(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip().lower())


def detect_conflicts(sources: List[SourceRecord]) -> List[ConflictItem]:
    """Scan enabled sources for conflicting numeric, price, or parameter claims."""
    enabled = [s for s in sources if s.enabled]
    # topic_key -> list of (category, normalized_value, raw_claim, source, locator)
    claims_by_topic: Dict[Tuple[str, str], List[Tuple[str, str, SourceRecord, str]]] = defaultdict(list)

    for src in enabled:
        for blk in src.blocks:
            text = blk.text
            for category, pattern in CLAIM_PATTERNS:
                for m in pattern.finditer(text):
                    topic = _normalize_topic(m.group(1))
                    val = m.group(2).strip()
                    norm_val = re.sub(r"\s+", "", val.lower())
                    locator = blk.provenance.format_locator()
                    claims_by_topic[(category, topic)].append((norm_val, f"{m.group(1).strip()}: {val}", src, locator))

    conflicts: List[ConflictItem] = []
    seen_pairs: set[Tuple[str, str, str]] = set()

    for (category, topic), entries in claims_by_topic.items():
        # Compare entries from distinct sources with differing normalized values
        for i in range(len(entries)):
            val_a, claim_a, src_a, loc_a = entries[i]
            for j in range(i + 1, len(entries)):
                val_b, claim_b, src_b, loc_b = entries[j]
                if src_a.source_id == src_b.source_id:
                    continue
                if val_a == val_b:
                    continue
                pair_key = (topic, min(src_a.source_id, src_b.source_id), max(src_a.source_id, src_b.source_id))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                conflicts.append(
                    ConflictItem(
                        category=category,
                        topic=topic,
                        claim_a=claim_a,
                        source_a_id=src_a.source_id,
                        source_a_title=src_a.title,
                        source_a_updated=src_a.source_updated_at or "Unknown",
                        source_a_locator=loc_a,
                        claim_b=claim_b,
                        source_b_id=src_b.source_id,
                        source_b_title=src_b.title,
                        source_b_updated=src_b.source_updated_at or "Unknown",
                        source_b_locator=loc_b,
                        status="Needs review",
                    )
                )

    return conflicts
