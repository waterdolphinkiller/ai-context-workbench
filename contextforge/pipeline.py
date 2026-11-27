"""Declarative, Composable Pipeline DAG Engine (`workflow.yaml` / JSON).

Allows reproducible, shareable Context Pipelines composed of pluggable PipelineStages:
  - deduplicate (exact, near SimHash-LSH, boilerplate)
  - structural_chunk
  - relevance_filter
  - summary_layer
  - budget_fit
  - detect_conflicts
  - redact_secrets
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from contextforge.chunking import build_structural_chunks
from contextforge.conflicts import detect_conflicts
from contextforge.dedup import deduplicate_sources
from contextforge.models import ConflictItem, ContextChunk, DeduplicationReport, SourceRecord
from contextforge.registry import PluginRegistry, default_registry
from contextforge.code_skeleton import compress_code_to_skeleton
from contextforge.security import redact_secrets
from contextforge.tokenizer import estimate_tokens, fit_chunks_to_budget


@dataclass
class PipelineContext:
    project_id: str
    profile_id: str
    sources: List[SourceRecord]
    allowed_block_ids: Optional[set[str]] = None
    merged_citations: Dict[str, List[str]] = field(default_factory=dict)
    chunks: List[ContextChunk] = field(default_factory=list)
    dedup_report: Optional[DeduplicationReport] = None
    conflicts: List[ConflictItem] = field(default_factory=list)
    redactions_applied: int = 0
    stage_logs: List[Dict[str, Any]] = field(default_factory=list)


def _stage_deduplicate(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    kept, rep, merged = deduplicate_sources(
        sources=ctx.sources,
        similarity_threshold=float(params.get("threshold", 0.82)),
        policy=str(params.get("policy", "keep_latest")),
        remove_boilerplate=bool(params.get("remove_boilerplate", True)),
    )
    ctx.allowed_block_ids = {b.block_id for b in kept}
    ctx.merged_citations = merged
    ctx.dedup_report = rep
    ctx.stage_logs.append({"stage": "deduplicate", "removed_blocks": rep.removed_block_count, "tokens_saved": rep.tokens_saved})
    return ctx


def _stage_structural_chunk(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    max_tokens = int(params.get("max_chunk_tokens", 800))
    ctx.chunks = build_structural_chunks(
        sources=ctx.sources,
        allowed_block_ids=ctx.allowed_block_ids,
        merged_citations=ctx.merged_citations,
        max_chunk_tokens=max_tokens,
        profile_id=ctx.profile_id,
    )
    ctx.stage_logs.append({"stage": "structural_chunk", "chunk_count": len(ctx.chunks)})
    return ctx


def _stage_relevance_filter(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    query = str(params.get("query", "")).strip()
    if not query:
        return ctx
    if not ctx.chunks:
        _stage_structural_chunk(ctx, {})
    q_terms = {w.lower() for w in re.findall(r"[a-zA-Z0-9]{2,}", query)} | {s[i:i+2] for s in re.findall(r"[\u4e00-\u9fff]+", query) for i in range(max(1, len(s)-1))}
    before = len(ctx.chunks)
    ctx.chunks = [
        c for c in ctx.chunks
        if any(t in (c.text + " " + " ".join(c.heading_path) + " " + c.source_title).lower() for t in q_terms)
    ]
    ctx.stage_logs.append({"stage": "relevance_filter", "kept": len(ctx.chunks), "filtered_out": before - len(ctx.chunks)})
    return ctx


def _stage_summary_layer(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    if not ctx.chunks:
        _stage_structural_chunk(ctx, {})
    max_sent = int(params.get("max_sentences", 2))
    out: List[ContextChunk] = []
    for ch in ctx.chunks:
        sents = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", ch.text.strip()) if s.strip()][:max_sent]
        summary = " ".join(sents) if sents else ch.text[:240]
        cp = ch.model_copy(deep=True)
        cp.text = summary
        cp.token_count = estimate_tokens(summary, profile_id=ctx.profile_id)
        cp.is_summary_layer = True
        out.append(cp)
    ctx.chunks = out
    ctx.stage_logs.append({"stage": "summary_layer", "chunk_count": len(ctx.chunks)})
    return ctx


def _stage_budget_fit(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    if not ctx.chunks:
        _stage_structural_chunk(ctx, {})
    pid = str(params.get("profile_id") or ctx.profile_id)
    window = params.get("custom_window")
    inc, over = fit_chunks_to_budget(ctx.sources, ctx.chunks, profile_id=pid, custom_window=int(window) if window else None)
    ctx.chunks = inc
    ctx.stage_logs.append({"stage": "budget_fit", "included": len(inc), "overflow": len(over)})
    return ctx


def _stage_detect_conflicts(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    ctx.conflicts = detect_conflicts(ctx.sources)
    ctx.stage_logs.append({"stage": "detect_conflicts", "conflicts_found": len(ctx.conflicts)})
    return ctx


def _stage_redact_secrets(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    if not ctx.chunks:
        _stage_structural_chunk(ctx, {})
    total = 0
    for ch in ctx.chunks:
        ch.text, n = redact_secrets(ch.text)
        total += n
    ctx.redactions_applied += total
    ctx.stage_logs.append({"stage": "redact_secrets", "redactions": total})
    return ctx



def _stage_code_skeleton(ctx: PipelineContext, params: Dict[str, Any]) -> PipelineContext:
    if not ctx.chunks:
        _stage_structural_chunk(ctx, {})
    saved = 0
    for ch in ctx.chunks:
        if "```" in ch.text:
            before = ch.token_count
            ch.text = compress_code_to_skeleton(ch.text)
            ch.token_count = estimate_tokens(ch.text, profile_id=ctx.profile_id)
            saved += max(0, before - ch.token_count)
    ctx.stage_logs.append({"stage": "code_skeleton", "tokens_saved": saved})
    return ctx

def register_builtin_stages(registry: PluginRegistry = default_registry) -> None:
    registry.register_stage("deduplicate", _stage_deduplicate)
    registry.register_stage("structural_chunk", _stage_structural_chunk)
    registry.register_stage("relevance_filter", _stage_relevance_filter)
    registry.register_stage("summary_layer", _stage_summary_layer)
    registry.register_stage("budget_fit", _stage_budget_fit)
    registry.register_stage("detect_conflicts", _stage_detect_conflicts)
    registry.register_stage("redact_secrets", _stage_redact_secrets)
    registry.register_stage("code_skeleton", _stage_code_skeleton)


register_builtin_stages(default_registry)


class PipelineEngine:
    """Executes declarative multi-stage Context Pipelines from workflow.yaml or dict specs."""

    def __init__(self, registry: PluginRegistry = default_registry) -> None:
        self.registry = registry

    def load_yaml(self, path: Path) -> Dict[str, Any]:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def run(
        self,
        project_id: str,
        sources: List[SourceRecord],
        spec: Dict[str, Any],
        default_profile: str = "claude-sonnet-5.5",
    ) -> PipelineContext:
        profile_id = str(spec.get("profile_id") or default_profile)
        ctx = PipelineContext(project_id=project_id, profile_id=profile_id, sources=sources)
        steps = spec.get("stages") or spec.get("steps") or []
        for step in steps:
            if isinstance(step, str):
                name, params = step, {}
            else:
                name = str(step.get("stage") or step.get("name") or "")
                params = dict(step.get("params") or {})
            stage_fn = self.registry.get_stage(name)
            if stage_fn is None:
                raise ValueError(f"Unknown pipeline stage '{name}'. Registered: {self.registry.list_plugins()['stages']}")
            ctx = stage_fn(ctx, params)
        if not ctx.chunks and ctx.sources:
            ctx = _stage_structural_chunk(ctx, {})
        return ctx
