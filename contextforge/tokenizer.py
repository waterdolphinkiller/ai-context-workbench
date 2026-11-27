"""Innovation 6: Model-Aware Token Counter & Budget Optimizer.

Transparently distinguishes exact tokenizer output (when a model-family tokenizer library
such as tiktoken is installed) from family-calibrated estimates — never misrepresenting
estimates as exact token counts.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Tuple

from contextforge.models import ContextChunk, ModelProfile, SourceRecord, TokenBudgetReport

try:
    import tiktoken  # type: ignore

    _HAS_TIKTOKEN = True
except Exception:
    tiktoken = None
    _HAS_TIKTOKEN = False


MODEL_PROFILES: Dict[str, ModelProfile] = {
    "claude-sonnet-5.5": ModelProfile(
        profile_id="claude-sonnet-5.5",
        name="Claude Sonnet 5.5 (1M)",
        family="anthropic",
        context_window=1_000_000,
        system_reserve=4_000,
        prompt_reserve=6_000,
        answer_reserve=10_000,
        chars_per_token=3.8,
        tokenizer_mode="estimated",
    ),
    "gpt-6.2": ModelProfile(
        profile_id="gpt-6.2",
        name="GPT-6.2 Astra / Sol (1M)",
        family="openai",
        context_window=1_050_000,
        system_reserve=4_000,
        prompt_reserve=6_000,
        answer_reserve=8_000,
        chars_per_token=4.0,
        tokenizer_mode="exact" if _HAS_TIKTOKEN else "estimated",
    ),
    "gemini-4-neon": ModelProfile(
        profile_id="gemini-4-neon",
        name="Gemini 4 Neon (1M)",
        family="gemini",
        context_window=1_000_000,
        system_reserve=8_000,
        prompt_reserve=12_000,
        answer_reserve=16_000,
        chars_per_token=4.0,
        tokenizer_mode="estimated",
    ),
    "llama-3-local-8k": ModelProfile(
        profile_id="llama-3-local-8k",
        name="Local LLM / Ollama (8K)",
        family="llama",
        context_window=8_192,
        system_reserve=500,
        prompt_reserve=700,
        answer_reserve=1_500,
        chars_per_token=3.7,
        tokenizer_mode="estimated",
    ),
    "llama-3-local-32k": ModelProfile(
        profile_id="llama-3-local-32k",
        name="Local LLM / Ollama (32K)",
        family="llama",
        context_window=32_768,
        system_reserve=1_500,
        prompt_reserve=2_000,
        answer_reserve=4_000,
        chars_per_token=3.7,
        tokenizer_mode="estimated",
    ),
    "custom-100k": ModelProfile(
        profile_id="custom-100k",
        name="Custom Model Profile (100K)",
        family="custom",
        context_window=100_000,
        system_reserve=4_000,
        prompt_reserve=6_000,
        answer_reserve=10_000,
        chars_per_token=4.0,
        tokenizer_mode="estimated",
    ),
}


def get_model_profile(profile_id: str, custom_window: int | None = None) -> ModelProfile:
    base = MODEL_PROFILES.get(profile_id, MODEL_PROFILES["custom-100k"]).model_copy(deep=True)
    if custom_window is not None and custom_window > 0:
        base.context_window = custom_window
    return base


def estimate_tokens(text: str, profile_id: str = "claude-sonnet-5.5") -> int:
    """Count or estimate tokens calibrated for the selected model family (handles CJK + Latin + code)."""
    if not text:
        return 0
    profile = get_model_profile(profile_id)
    if profile.family == "openai" and _HAS_TIKTOKEN and tiktoken is not None:
        try:
            enc = tiktoken.get_encoding("o200k_base")
            return len(enc.encode(text))
        except Exception:
            pass

    # Calibrated multilingual estimator: CJK chars average ~1.5 tokens/char; Latin/code ~1/chars_per_token
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    other_chars = max(0, len(text) - cjk_chars)
    est = math.ceil(cjk_chars * 1.45 + other_chars / profile.chars_per_token)
    return max(1, est)


def compute_token_budget(
    sources: List[SourceRecord],
    chunks: List[ContextChunk],
    profile_id: str = "claude-sonnet-5.5",
    custom_window: int | None = None,
) -> TokenBudgetReport:
    profile = get_model_profile(profile_id, custom_window=custom_window)
    available = max(
        0,
        profile.context_window - profile.system_reserve - profile.prompt_reserve - profile.answer_reserve,
    )

    by_source_map: Dict[str, Dict[str, Any]] = {}
    by_section_map: Dict[str, Dict[str, Any]] = {}

    for src in sources:
        if not src.enabled:
            continue
        by_source_map[src.source_id] = {
            "source_id": src.source_id,
            "title": src.title,
            "source_type": src.source_type.value,
            "locked": src.locked,
            "priority": src.priority,
            "tokens": 0,
            "chunks": 0,
        }

    total_tokens = 0
    for ch in chunks:
        tok = estimate_tokens(ch.text, profile_id=profile.profile_id)
        total_tokens += tok
        if ch.source_id in by_source_map:
            by_source_map[ch.source_id]["tokens"] += tok
            by_source_map[ch.source_id]["chunks"] += 1
        sec_key = f"{ch.source_title} :: {' > '.join(ch.heading_path) or 'Root'}"
        if sec_key not in by_section_map:
            by_section_map[sec_key] = {
                "source_id": ch.source_id,
                "source_title": ch.source_title,
                "section": " > ".join(ch.heading_path) or "Root",
                "tokens": 0,
            }
        by_section_map[sec_key]["tokens"] += tok

    by_source = sorted(by_source_map.values(), key=lambda x: x["tokens"], reverse=True)
    by_section = sorted(by_section_map.values(), key=lambda x: x["tokens"], reverse=True)[:25]

    over_budget = max(0, total_tokens - available)
    remaining = max(0, available - total_tokens)
    utilization = round((total_tokens / available * 100.0), 2) if available > 0 else 100.0

    actions: List[str] = []
    if over_budget > 0:
        actions.append(f"Over budget by {over_budget:,} tokens. Run Deduplication + Boilerplate Removal first.")
        actions.append("Lock critical sources and apply Compression Lab (Hierarchical or Relevance Filter).")
        actions.append("Or split into multiple budget-fitted Context Packs.")
    else:
        actions.append(f"Within budget ({remaining:,} tokens headroom remaining for additional sources).")

    disclosure = (
        f"Exact BPE token count via tiktoken (o200k_base) for {profile.name}."
        if profile.tokenizer_mode == "exact"
        else f"Estimated token count calibrated for {profile.family} family ({profile.chars_per_token} chars/token Latin, 1.45 tokens/char CJK); not an exact model tokenizer."
    )

    return TokenBudgetReport(
        profile=profile,
        available_for_sources=available,
        current_source_tokens=total_tokens,
        over_budget_tokens=over_budget,
        remaining_tokens=remaining,
        utilization_pct=utilization,
        tokenizer_disclosure=disclosure,
        by_source=by_source,
        by_section=by_section,
        recommended_actions=actions,
    )


def fit_chunks_to_budget(
    sources: List[SourceRecord],
    chunks: List[ContextChunk],
    profile_id: str = "claude-sonnet-5.5",
    custom_window: int | None = None,
) -> Tuple[List[ContextChunk], List[ContextChunk]]:
    """Select chunks fitting within available budget, prioritizing locked and higher-priority sources.

    Returns (included_chunks, overflow_chunks).
    """
    profile = get_model_profile(profile_id, custom_window=custom_window)
    available = max(
        0,
        profile.context_window - profile.system_reserve - profile.prompt_reserve - profile.answer_reserve,
    )
    src_map = {s.source_id: s for s in sources}

    # Sort by (locked DESC, priority DESC, original index ASC)
    ranked = sorted(
        chunks,
        key=lambda c: (
            1 if (src_map.get(c.source_id) and src_map[c.source_id].locked) else 0,
            src_map[c.source_id].priority if c.source_id in src_map else 5,
            -c.index,
        ),
        reverse=True,
    )

    included: List[ContextChunk] = []
    overflow: List[ContextChunk] = []
    used = 0
    for ch in ranked:
        tok = estimate_tokens(ch.text, profile_id=profile.profile_id)
        if used + tok <= available:
            included.append(ch)
            used += tok
        else:
            overflow.append(ch)

    included.sort(key=lambda c: c.index)
    overflow.sort(key=lambda c: c.index)
    return included, overflow


def split_chunks_into_packs(
    chunks: List[ContextChunk],
    profile_id: str = "claude-sonnet-5.5",
    custom_window: int | None = None,
) -> List[List[ContextChunk]]:
    """Split a large set of chunks into multiple budget-safe Context Packs without losing any source."""
    profile = get_model_profile(profile_id, custom_window=custom_window)
    available = max(
        500,
        profile.context_window - profile.system_reserve - profile.prompt_reserve - profile.answer_reserve,
    )
    packs: List[List[ContextChunk]] = []
    current_pack: List[ContextChunk] = []
    current_tokens = 0

    for ch in chunks:
        tok = estimate_tokens(ch.text, profile_id=profile.profile_id)
        if current_pack and current_tokens + tok > available:
            packs.append(current_pack)
            current_pack = []
            current_tokens = 0
        current_pack.append(ch)
        current_tokens += tok

    if current_pack:
        packs.append(current_pack)
    return packs
