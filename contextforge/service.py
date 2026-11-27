"""High-Level WorkbenchService orchestrating all AI Context Workbench engines."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from contextforge.chunking import build_structural_chunks
from contextforge.compression import run_compression_lab
from contextforge.conflicts import detect_conflicts
from contextforge.dedup import deduplicate_sources
from contextforge.exporter import (
    build_context_pack_files,
    export_chunks_csv,
    export_chunks_jsonl,
    export_context_pack_folder,
    export_context_pack_zip,
)
from contextforge.models import (
    ConflictItem,
    ContextChunk,
    ContextPackManifest,
    ContextTestCase,
    ContextTestResult,
    DeduplicationReport,
    ExtractionQualityReport,
    ParserComparisonReport,
    Project,
    ProjectVersion,
    SourceRecord,
    SourceType,
    TokenBudgetReport,
    VersionDiffReport,
    content_sha256,
    short_id,
)
from contextforge.jobs import JobManager
from contextforge.parsers.router import ParserRouter
from contextforge.pipeline import PipelineEngine
from contextforge.registry import default_registry
from contextforge.quality import evaluate_extraction_quality
from contextforge.storage import WorkbenchStore
from contextforge.test_suite import run_context_test_suite
from contextforge.tokenizer import compute_token_budget, estimate_tokens, fit_chunks_to_budget
from contextforge.versioning import create_version_snapshot, diff_versions


class WorkbenchService:
    """Unified application service backing the FastAPI server, CLI, and MCP server."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.store = WorkbenchStore(db_path=db_path)
        self.router = ParserRouter()
        self.pipeline = PipelineEngine(registry=default_registry)
        self.jobs = JobManager(max_workers=4)

    def close(self) -> None:
        self.jobs.shutdown(wait=False)
        self.store.close()

    # ---------- Projects ----------
    def create_project(self, name: str, description: str = "", target_profile: str = "claude-sonnet-5.5") -> Project:
        proj = Project(name=name, description=description, target_profile=target_profile)
        return self.store.save_project(proj)

    def get_project(self, project_id: str) -> Optional[Project]:
        return self.store.get_project(project_id)

    def list_projects(self) -> List[Project]:
        return self.store.list_projects()

    def delete_project(self, project_id: str) -> bool:
        return self.store.delete_project(project_id)

    # ---------- Ingestion ----------
    def add_source(
        self,
        project_id: str,
        file_path: Optional[Path] = None,
        raw_text: Optional[str] = None,
        url: Optional[str] = None,
        source_type: Optional[SourceType] = None,
        title: Optional[str] = None,
        mode: str = "auto",
        tags: Optional[List[str]] = None,
        priority: int = 5,
        locked: bool = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> SourceRecord:
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")

        source_id = short_id("src")
        uri = url or (str(file_path) if file_path else f"inline://{title or source_id}")
        opts = dict(options or {})
        if title:
            opts["title"] = title

        parsed = self.router.parse(
            source_id=source_id,
            file_path=file_path,
            raw_text=raw_text,
            url=url,
            source_type=source_type,
            original_uri=uri,
            mode=mode,
            options=opts,
        )

        total_tok = 0
        for b in parsed.blocks:
            b.ensure_hash()
            b.token_estimate = estimate_tokens(b.text, profile_id=proj.target_profile)
            total_tok += b.token_estimate

        joined_text = "\n".join(b.text for b in parsed.blocks)
        src = SourceRecord(
            source_id=source_id,
            project_id=project_id,
            source_type=parsed.source_type,
            title=title or parsed.title,
            original_uri=uri,
            status="error" if parsed.metadata.get("corrupted_file") else ("warning" if parsed.warnings else "parsed"),
            enabled=True,
            locked=locked,
            priority=priority,
            tags=tags or [],
            parser_used=parsed.parser_name,
            parser_version=parsed.parser_version,
            content_hash=content_sha256(joined_text)[:16],
            source_updated_at=parsed.source_updated_at,
            page_count=parsed.page_count,
            token_count=total_tok,
            block_count=len(parsed.blocks),
            warnings=parsed.warnings,
            metadata=parsed.metadata,
            blocks=parsed.blocks,
        )
        self.store.save_source(src, save_blocks=True)
        self.update_source_chunks(project_id, src)
        return src



    def add_zip_bundle_detailed(
        self,
        project_id: str,
        zip_path: Path,
        mode: str = "auto",
        max_files: int = 100,
    ) -> Dict[str, Any]:
        """Safely batch-ingest a .zip archive and transparently report any corrupted/skipped entries."""
        import tempfile
        import zipfile
        from contextforge.security import validate_archive_safety

        validate_archive_safety(zip_path)
        ingested: List[SourceRecord] = []
        skipped: List[Dict[str, str]] = []
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with zipfile.ZipFile(zip_path, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    rel = Path(info.filename)
                    if "__MACOSX" in rel.parts or rel.name.startswith("._"):
                        continue
                    dest = td_path / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(info.filename))
                    try:
                        src = self.add_source(project_id=project_id, file_path=dest, title=str(rel), mode=mode)
                        if src.status == "error":
                            self.delete_source(src.source_id)
                            skipped.append({"file": str(rel), "reason": "; ".join(src.warnings) or "Corrupted file"})
                        else:
                            ingested.append(src)
                    except Exception as exc:
                        skipped.append({"file": str(rel), "reason": f"{type(exc).__name__}: {exc}"})
                    if len(ingested) >= max_files:
                        break
        return {"ingested": ingested, "skipped": skipped}

    def add_zip_bundle(
        self,
        project_id: str,
        zip_path: Path,
        mode: str = "auto",
        max_files: int = 100,
    ) -> List[SourceRecord]:
        """Safely validate and batch-ingest all supported files inside a .zip bundle."""
        import tempfile
        import zipfile
        from contextforge.security import validate_archive_safety

        validate_archive_safety(zip_path)
        ingested: List[SourceRecord] = []
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with zipfile.ZipFile(zip_path, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    rel = Path(info.filename)
                    if "__MACOSX" in rel.parts or rel.name.startswith("._"):
                        continue
                    dest = td_path / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(info.filename))
                    try:
                        src = self.add_source(
                            project_id=project_id,
                            file_path=dest,
                            title=str(rel),
                            mode=mode,
                        )
                        ingested.append(src)
                    except Exception:
                        continue
                    if len(ingested) >= max_files:
                        break
        return ingested

    def list_sources(self, project_id: str, include_blocks: bool = False) -> List[SourceRecord]:
        return self.store.list_sources(project_id, include_blocks=include_blocks)

    def get_source(self, source_id: str, include_blocks: bool = True) -> Optional[SourceRecord]:
        return self.store.get_source(source_id, include_blocks=include_blocks)

    def update_source_flags(
        self,
        source_id: str,
        enabled: Optional[bool] = None,
        locked: Optional[bool] = None,
        priority: Optional[int] = None,
        tags: Optional[List[str]] = None,
    ) -> SourceRecord:
        src = self.store.get_source(source_id, include_blocks=True)
        if not src:
            raise KeyError(f"Source not found: {source_id}")
        if enabled is not None:
            src.enabled = enabled
        if locked is not None:
            src.locked = locked
        if priority is not None:
            src.priority = max(1, min(10, priority))
        if tags is not None:
            src.tags = tags
        self.store.save_source(src, save_blocks=False)
        if src.enabled:
            self.update_source_chunks(src.project_id, src)
        else:
            self.store.replace_source_chunks(src.project_id, src.source_id, [])
        return src

    def delete_source(self, source_id: str) -> bool:
        src = self.store.get_source(source_id, include_blocks=False)
        if not src:
            return False
        pid = src.project_id
        return self.store.delete_source(source_id)


    def update_source_chunks(self, project_id: str, src: SourceRecord, max_chunk_tokens: int = 800) -> List[ContextChunk]:
        """O(source_blocks) incremental chunking & FTS5 index update for a single source."""
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        start_idx = self.store.next_chunk_index(project_id)
        chunks = build_structural_chunks(
            sources=[src],
            max_chunk_tokens=max_chunk_tokens,
            profile_id=proj.target_profile,
            start_index=start_idx,
        )
        self.store.replace_source_chunks(project_id, src.source_id, chunks)
        return chunks

    def run_workflow(self, project_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a declarative workflow.yaml / dict Pipeline DAG."""
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
        ctx = self.pipeline.run(project_id=project_id, sources=sources, spec=spec, default_profile=proj.target_profile)
        return {
            "project_id": project_id,
            "profile_id": ctx.profile_id,
            "chunk_count": len(ctx.chunks),
            "total_tokens": sum(c.token_count for c in ctx.chunks),
            "conflicts_count": len(ctx.conflicts),
            "redactions_applied": ctx.redactions_applied,
            "stage_logs": ctx.stage_logs,
        }

    def list_plugins(self) -> Dict[str, List[str]]:
        return default_registry.list_plugins()

    # ---------- Multi-Parser Compare & Quality ----------
    def compare_parsers(self, file_path: Path, source_type: Optional[SourceType] = None) -> ParserComparisonReport:
        return self.router.compare_parsers(file_path=file_path, source_type=source_type)

    def get_quality_reports(self, project_id: str, source_id: Optional[str] = None) -> List[ExtractionQualityReport]:
        if source_id:
            src = self.store.get_source(source_id, include_blocks=True)
            return [evaluate_extraction_quality(src)] if src else []
        sources = self.store.list_sources(project_id, include_blocks=True)
        return [evaluate_extraction_quality(s) for s in sources]

    # ---------- Chunks, Search, Dedup, Budget, Compression, Conflicts ----------
    def rebuild_chunks(self, project_id: str, max_chunk_tokens: int = 800, deduplicate: bool = False) -> List[ContextChunk]:
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
        allowed_ids = None
        merged = None
        if deduplicate:
            kept, _, merged = deduplicate_sources(sources)
            allowed_ids = {b.block_id for b in kept}
        chunks = build_structural_chunks(
            sources=sources,
            allowed_block_ids=allowed_ids,
            merged_citations=merged,
            max_chunk_tokens=max_chunk_tokens,
            profile_id=proj.target_profile,
        )
        self.store.replace_project_chunks(project_id, chunks)
        return chunks

    def list_chunks(self, project_id: str) -> List[ContextChunk]:
        return self.store.list_chunks(project_id)

    def get_chunk(self, chunk_id: str) -> Optional[ContextChunk]:
        return self.store.get_chunk(chunk_id)

    def search_context(self, project_id: str, query: str, limit: int = 10) -> List[ContextChunk]:
        return self.store.search_chunks(project_id, query=query, limit=limit)

    def run_deduplication(
        self,
        project_id: str,
        similarity_threshold: float = 0.82,
        policy: str = "keep_latest",
        remove_boilerplate: bool = True,
    ) -> DeduplicationReport:
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
        _, report, _ = deduplicate_sources(
            sources=sources,
            similarity_threshold=similarity_threshold,
            policy=policy,
            remove_boilerplate=remove_boilerplate,
        )
        return report

    def get_token_budget(
        self,
        project_id: str,
        profile_id: Optional[str] = None,
        custom_window: Optional[int] = None,
    ) -> TokenBudgetReport:
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        pid = profile_id or proj.target_profile
        sources = self.store.list_sources(project_id, include_blocks=False, enabled_only=True)
        chunks = self.store.list_chunks(project_id)
        return compute_token_budget(sources=sources, chunks=chunks, profile_id=pid, custom_window=custom_window)

    def run_compression(
        self,
        project_id: str,
        strategies: List[str],
        profile_id: Optional[str] = None,
        relevance_query: Optional[str] = None,
        similarity_threshold: float = 0.82,
    ) -> Dict[str, Any]:
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
        return run_compression_lab(
            sources=sources,
            strategies=strategies,
            profile_id=profile_id or proj.target_profile,
            relevance_query=relevance_query,
            similarity_threshold=similarity_threshold,
        )

    def detect_conflicts(self, project_id: str) -> List[ConflictItem]:
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
        return detect_conflicts(sources)

    # ---------- Versioning ----------
    def snapshot_version(self, project_id: str, label: str = "") -> ProjectVersion:
        def _build(next_num: int) -> ProjectVersion:
            sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)
            chunks = self.store.list_chunks(project_id)
            return create_version_snapshot(project_id, next_num, sources, chunks, label=label)

        return self.store.allocate_and_save_version(project_id, _build)

    def list_versions(self, project_id: str) -> List[ProjectVersion]:
        return self.store.list_versions(project_id)

    def compare_versions(self, project_id: str, from_version: int, to_version: int) -> VersionDiffReport:
        versions = {v.version_number: v for v in self.store.list_versions(project_id)}
        if from_version not in versions or to_version not in versions:
            raise KeyError(f"Version(s) not found: from={from_version}, to={to_version}")
        return diff_versions(versions[from_version], versions[to_version])

    def set_active_version(self, project_id: str, version_number: int) -> bool:
        return self.store.set_active_version(project_id, version_number)

    # ---------- Context Test Suite ----------
    def add_test_case(self, project_id: str, case: ContextTestCase) -> ContextTestCase:
        return self.store.save_test_case(project_id, case)

    def list_test_cases(self, project_id: str) -> List[ContextTestCase]:
        return self.store.list_test_cases(project_id)

    def run_tests(self, project_id: str) -> List[ContextTestResult]:
        cases = self.store.list_test_cases(project_id)
        chunks = self.store.list_chunks(project_id)
        sources = self.store.list_sources(project_id, include_blocks=False, enabled_only=True)
        valid_ids = {s.source_id for s in sources}
        return run_context_test_suite(cases=cases, chunks=chunks, valid_source_ids=valid_ids)

    # ---------- Context Pack Export ----------
    def build_context_pack(
        self,
        project_id: str,
        pack_variant: str = "full",  # full | optimized
        profile_id: Optional[str] = None,
        strategies: Optional[List[str]] = None,
        relevance_query: Optional[str] = None,
        sanitize_secrets: bool = True,
        fit_budget: bool = False,
    ) -> tuple[ContextPackManifest, Dict[str, str], List[ContextChunk]]:
        proj = self.store.get_project(project_id)
        if not proj:
            raise KeyError(f"Project not found: {project_id}")
        pid = profile_id or proj.target_profile
        sources = self.store.list_sources(project_id, include_blocks=True, enabled_only=True)

        if pack_variant == "optimized":
            lab = run_compression_lab(
                sources=sources,
                strategies=strategies or ["remove_duplicates", "remove_boilerplate"],
                profile_id=pid,
                relevance_query=relevance_query,
            )
            chunks = lab["optimized_chunks"]
        else:
            chunks = self.store.list_chunks(project_id)
            if not chunks and sources:
                chunks = self.rebuild_chunks(project_id)

        if fit_budget:
            chunks, _ = fit_chunks_to_budget(sources=sources, chunks=chunks, profile_id=pid)

        quality_reports = [evaluate_extraction_quality(s) for s in sources]
        budget_report = compute_token_budget(sources=sources, chunks=chunks, profile_id=pid)
        conflicts = detect_conflicts(sources)

        versions = self.store.list_versions(project_id)
        diff_rep = None
        if len(versions) >= 2:
            diff_rep = diff_versions(versions[1], versions[0])

        manifest, files = build_context_pack_files(
            project=proj,
            sources=sources,
            chunks=chunks,
            quality_reports=quality_reports,
            budget_report=budget_report,
            conflicts=conflicts,
            diff_report=diff_rep,
            pack_variant=pack_variant,
            sanitize_secrets=sanitize_secrets,
        )
        return manifest, files, chunks

    def export_zip(self, project_id: str, output_path: Optional[Path] = None, **kwargs: Any) -> bytes:
        _, files, _ = self.build_context_pack(project_id, **kwargs)
        return export_context_pack_zip(files, output_path=output_path)

    def export_folder(self, project_id: str, output_dir: Path, **kwargs: Any) -> Path:
        _, files, _ = self.build_context_pack(project_id, **kwargs)
        return export_context_pack_folder(files, output_dir=output_dir)

    def export_jsonl(self, project_id: str, **kwargs: Any) -> str:
        _, _, chunks = self.build_context_pack(project_id, **kwargs)
        return export_chunks_jsonl(chunks, sanitize_secrets=kwargs.get("sanitize_secrets", True))

    def export_csv(self, project_id: str, **kwargs: Any) -> str:
        _, _, chunks = self.build_context_pack(project_id, **kwargs)
        return export_chunks_csv(chunks, sanitize_secrets=kwargs.get("sanitize_secrets", True))
