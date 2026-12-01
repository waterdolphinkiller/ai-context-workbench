"""FastAPI Local-First REST API & Web Studio Server for AI Context Workbench."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from contextforge import __version__
from contextforge.ai_ergonomics import (
    FORMAT_ALIASES,
    PROFILE_ALIASES,
    VARIANT_ALIASES,
    build_ai_error,
    format_prompt_ready_context,
    resolve_export_format,
    resolve_pack_variant,
    resolve_profile_id,
)
from contextforge.models import ContextTestCase, SourceType
from contextforge.security import SecurityViolationError
from contextforge.service import WorkbenchService
from contextforge.tokenizer import MODEL_PROFILES, estimate_tokens


class CreateProjectRequest(BaseModel):
    name: str
    description: str = ""
    target_profile: str = "claude-sonnet-5.5"


class IngestTextRequest(BaseModel):
    title: str
    raw_text: str
    source_type: SourceType = SourceType.MARKDOWN
    original_uri: str = ""
    priority: int = 5
    locked: bool = False
    tags: List[str] = Field(default_factory=list)


class IngestUrlRequest(BaseModel):
    url: str
    title: Optional[str] = None
    raw_html: Optional[str] = None
    priority: int = 5
    locked: bool = False


class UpdateSourceFlagsRequest(BaseModel):
    enabled: Optional[bool] = None
    locked: Optional[bool] = None
    priority: Optional[int] = None
    tags: Optional[List[str]] = None


class CompressionRequest(BaseModel):
    strategies: List[str] = Field(default_factory=lambda: ["remove_duplicates", "remove_boilerplate"])
    profile_id: Optional[str] = None
    relevance_query: Optional[str] = None
    similarity_threshold: float = 0.82


class SnapshotRequest(BaseModel):
    label: str = ""


class AIContextQueryRequest(BaseModel):
    query: str
    project_id: Optional[str] = None
    max_tokens: int = 4000
    profile_id: str = "claude-sonnet-5.5"
    output_format: str = "xml"  # xml | markdown | json
    limit: int = 12
    include_conflicts: bool = True
    sanitize_secrets: bool = True


class TokenCountRequest(BaseModel):
    text: str
    profile_id: str = "claude-sonnet-5.5"


def create_app(db_path: Optional[Path | str] = None) -> FastAPI:
    resolved_db = db_path or os.environ.get("CONTEXTFORGE_DB") or (Path.cwd() / ".contextforge" / "workbench.db")
    service = WorkbenchService(db_path=resolved_db)

    app = FastAPI(
        title="AI Context Workbench (ContextForge) API",
        version=__version__,
        description="Local-first AI Context Preparation Studio REST API",
    )
    app.state.service = service

    @app.on_event("shutdown")
    def _close_service() -> None:
        # Stops background jobs and closes the SQLite connection so the database file is released.
        service.close()

    uploads_dir =(Path(resolved_db).parent / "uploads") if str(resolved_db) != ":memory:" else (Path(tempfile.gettempdir()) / "contextforge_uploads")
    uploads_dir.mkdir(parents=True, exist_ok=True)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )


    def _resolve_project_or_404(project_id_or_name: Optional[str]):
        projects = service.list_projects()
        if not project_id_or_name:
            if len(projects) == 1:
                return projects[0], True
            raise HTTPException(
                status_code=400 if projects else 404,
                detail=build_ai_error(
                    error_code="PROJECT_ID_REQUIRED",
                    message="project_id is required when 0 or multiple projects exist.",
                    hint="Pass a valid project_id or project name, or create one first.",
                    valid_options=[p.project_id for p in projects[:10]],
                    suggested_next_call={"method": "GET", "path": "/api/projects"},
                ),
            )
        exact = service.get_project(project_id_or_name)
        if exact:
            return exact, False
        # Fuzzy match by project name (case-insensitive)
        low = project_id_or_name.strip().lower()
        for p in projects:
            if p.name.strip().lower() == low:
                return p, True
        raise HTTPException(
            status_code=404,
            detail=build_ai_error(
                error_code="PROJECT_NOT_FOUND",
                message=f"Project '{project_id_or_name}' not found.",
                hint="Call GET /api/projects to list valid project IDs, or create a new project via POST /api/projects.",
                valid_options=[p.project_id for p in projects[:10]],
                suggested_next_call={"method": "GET", "path": "/api/projects"},
            ),
        )

    @app.get("/llms.txt", summary="AI Agent capability manifest (llms.txt)", tags=["AI-Native"])
    def serve_llms_txt() -> PlainTextResponse:
        base_res = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
        llms_path = base_res / "llms.txt"
        if llms_path.exists():
            return PlainTextResponse(llms_path.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8")
        return PlainTextResponse("# AI Context Workbench (ContextForge)\n", media_type="text/plain; charset=utf-8")

    @app.get("/llms-full.txt", summary="Full AI-crawler reference document (GEO)", tags=["AI-Native"])
    def serve_llms_full_txt() -> PlainTextResponse:
        base_res = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
        p_full = base_res / "llms-full.txt"
        if p_full.exists():
            return PlainTextResponse(p_full.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8")
        return PlainTextResponse("# AI Context Workbench (ContextForge)\n", media_type="text/plain; charset=utf-8")

    @app.get("/api/ai/manifest", summary="Machine-readable AI Agent tool & alias catalog", tags=["AI-Native"])
    def ai_manifest() -> Dict[str, Any]:
        return {
            "app": "AI Context Workbench (ContextForge)",
            "version": __version__,
            "one_shot_endpoint": "/api/ai/context-query",
            "openapi_url": "/openapi.json",
            "llms_txt_url": "/llms.txt",
            "profile_aliases": PROFILE_ALIASES,
            "format_aliases": FORMAT_ALIASES,
            "variant_aliases": VARIANT_ALIASES,
            "plugins": service.list_plugins(),
        }

    @app.post(
        "/api/ai/context-query",
        summary="One-shot prompt-ready context retrieval for AI Agents",
        description="Resolves project (ID, name, or auto-selects single project) and fuzzy model profile, searches via FTS5, packs strictly inside max_tokens, redacts secrets, attaches conflict warnings, and returns ready-to-inject XML, Markdown, or JSON.",
        tags=["AI-Native"],
    )
    def ai_context_query(req: AIContextQueryRequest) -> Dict[str, Any]:
        proj, proj_fuzzy = _resolve_project_or_404(req.project_id)
        resolved_profile, prof_fuzzy, prof_note = resolve_profile_id(req.profile_id, default=proj.target_profile)
        chunks = service.search_context(proj.project_id, query=req.query, limit=min(50, max(1, req.limit)))
        conflicts = service.detect_conflicts(proj.project_id) if req.include_conflicts else []
        packed = format_prompt_ready_context(
            project_name=proj.name,
            query=req.query,
            chunks=chunks,
            conflicts=conflicts,
            max_tokens=max(200, req.max_tokens),
            profile_id=resolved_profile,
            output_format=req.output_format,
            sanitize_secrets=req.sanitize_secrets,
        )
        packed["resolved_inputs"] = {
            "project_id": proj.project_id,
            "project_fuzzy_matched": proj_fuzzy,
            "profile_id": resolved_profile,
            "profile_fuzzy_matched": prof_fuzzy,
            "profile_note": prof_note,
        }
        return packed

    @app.get("/api/health", summary="Health & local-first status")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "app": "ContextForge", "version": __version__, "local_first": True}

    @app.get("/api/profiles")
    def list_profiles() -> List[Dict[str, Any]]:
        return [p.model_dump() for p in MODEL_PROFILES.values()]

    @app.post("/api/tools/token-count")
    def quick_token_count(req: TokenCountRequest) -> Dict[str, Any]:
        profile = MODEL_PROFILES.get(req.profile_id, MODEL_PROFILES["custom-100k"])
        tok = estimate_tokens(req.text, profile_id=profile.profile_id)
        return {
            "profile_id": profile.profile_id,
            "profile_name": profile.name,
            "tokenizer_mode": profile.tokenizer_mode,
            "tokens": tok,
            "characters": len(req.text),
            "words": len(req.text.split()),
            "context_window": profile.context_window,
            "utilization_pct": round(tok / profile.context_window * 100.0, 3),
        }


    @app.get("/api/plugins")
    def list_plugins() -> Dict[str, List[str]]:
        return service.list_plugins()

    @app.post("/api/projects/{project_id}/pipeline/run")
    def run_pipeline_dag(project_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return service.run_workflow(project_id, spec)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/jobs")
    def list_jobs() -> List[Dict[str, Any]]:
        return service.jobs.list_jobs()

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> Dict[str, Any]:
        job = service.jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> Dict[str, Any]:
        job = service.jobs.cancel(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.to_dict()

    # ---------- Projects ----------
    @app.get("/api/projects")
    def list_projects() -> List[Dict[str, Any]]:
        return [p.model_dump() for p in service.list_projects()]

    @app.post("/api/projects")
    def create_project(req: CreateProjectRequest) -> Dict[str, Any]:
        proj = service.create_project(name=req.name, description=req.description, target_profile=req.target_profile)
        return proj.model_dump()

    @app.get("/api/projects/{project_id}", summary="Get project details (supports ID or exact name)")
    def get_project(project_id: str) -> Dict[str, Any]:
        proj, _ = _resolve_project_or_404(project_id)
        return proj.model_dump()

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str) -> Dict[str, Any]:
        ok = service.delete_project(project_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"deleted": True, "project_id": project_id}

    # ---------- Sources ----------
    @app.get("/api/projects/{project_id}/sources")
    def list_sources(project_id: str, include_blocks: bool = False) -> List[Dict[str, Any]]:
        sources = service.list_sources(project_id, include_blocks=include_blocks)
        return [s.model_dump(exclude=set() if include_blocks else {"blocks"}) for s in sources]

    @app.post("/api/projects/{project_id}/sources/text")
    def ingest_text(project_id: str, req: IngestTextRequest) -> Dict[str, Any]:
        try:
            src = service.add_source(
                project_id=project_id,
                raw_text=req.raw_text,
                source_type=req.source_type,
                title=req.title,
                priority=req.priority,
                locked=req.locked,
                tags=req.tags,
            )
            return src.model_dump(exclude={"blocks"})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except SecurityViolationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


    @app.post(
        "/api/projects/{project_id}/sources/github",
        summary="Ingest a public GitHub repository directly by URL",
        description="Downloads and indexes a public https://github.com/<owner>/<repo> branch archive with .gitignore filtering and file/line provenance.",
    )
    def ingest_github_repo(project_id: str, req: IngestUrlRequest) -> Dict[str, Any]:
        proj, _ = _resolve_project_or_404(project_id)
        try:
            src = service.add_source(
                project_id=proj.project_id,
                url=req.url,
                title=req.title,
                priority=req.priority,
                locked=req.locked,
            )
            return src.model_dump(exclude={"blocks"})
        except (SecurityViolationError, ValueError) as exc:
            raise HTTPException(
                status_code=400,
                detail=build_ai_error(
                    error_code="INVALID_GITHUB_URL",
                    message=str(exc),
                    hint="Provide a public GitHub repository URL like https://github.com/owner/repo or https://github.com/owner/repo/tree/main.",
                ),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub repository fetch failed: {exc}") from exc


    @app.post("/api/projects/{project_id}/sources/crawl", summary="Crawl a same-domain documentation site (SSRF-safe, bounded)")
    def crawl_docs_site(project_id: str, url: str = Query(...), max_pages: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
        proj, _ = _resolve_project_or_404(project_id)
        try:
            pages = service.router.web.crawl_site(start_url=url, max_pages=max_pages)
            ingested = []
            for p_res in pages:
                md_text = "\n\n".join(b.text for b in p_res.blocks)
                src = service.add_source(
                    project_id=proj.project_id,
                    raw_text=md_text,
                    source_type=SourceType.MARKDOWN,
                    title=p_res.title,
                )
                ingested.append(src.model_dump(exclude={"blocks"}))
            return {"crawled_pages": len(ingested), "sources": ingested}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=400, detail=build_ai_error("SSRF_BLOCKED", str(exc), "Use a public http(s) documentation URL.")) from exc

    @app.post("/api/projects/{project_id}/sources/url")
    def ingest_url(project_id: str, req: IngestUrlRequest) -> Dict[str, Any]:
        try:
            src = service.add_source(
                project_id=project_id,
                url=req.url,
                raw_text=req.raw_html,
                title=req.title,
                priority=req.priority,
                locked=req.locked,
            )
            return src.model_dump(exclude={"blocks"})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except SecurityViolationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"URL extraction failed: {exc}") from exc

    @app.post("/api/projects/{project_id}/sources/upload")
    async def upload_source(
        project_id: str,
        file: UploadFile = File(...),
        mode: str = Form("auto"),
        priority: int = Form(5),
        locked: bool = Form(False),
    ) -> Dict[str, Any]:
        suffix = Path(file.filename or "upload.txt").suffix
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td) / (Path(file.filename or "upload.txt").name)
            content = await file.read()
            tmp_path.write_bytes(content)
            try:
                if tmp_path.suffix.lower() == ".zip":
                    res_zip = service.add_zip_bundle_detailed(project_id=project_id, zip_path=tmp_path, mode=mode)
                    items = res_zip["ingested"]
                    return {"batch_zip": True, "ingested_count": len(items), "skipped_count": len(res_zip["skipped"]), "skipped_files": res_zip["skipped"], "sources": [x.model_dump(exclude={"blocks"}) for x in items]}
                src = service.add_source(
                    project_id=project_id,
                    file_path=tmp_path,
                    title=Path(file.filename or "upload").stem,
                    mode=mode,
                    priority=priority,
                    locked=locked,
                )
                if tmp_path.suffix.lower() == ".pdf":
                    (uploads_dir / f"{src.source_id}.pdf").write_bytes(content)
                return src.model_dump(exclude={"blocks"})
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except SecurityViolationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc


    @app.post("/api/projects/{project_id}/sources/url/async")
    def ingest_url_async(project_id: str, req: IngestUrlRequest) -> Dict[str, Any]:
        if not service.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")

        def _work(token, progress):
            token.raise_if_cancelled()
            progress(20.0, f"Validating & fetching {req.url}")
            src = service.add_source(
                project_id=project_id,
                url=req.url,
                raw_text=req.raw_html,
                title=req.title,
                priority=req.priority,
                locked=req.locked,
            )
            token.raise_if_cancelled()
            progress(100.0, "Completed")
            return src.model_dump(exclude={"blocks"})

        job = service.jobs.submit("ingest_url", _work)
        return job.to_dict()

    @app.post("/api/projects/{project_id}/sources/upload/async")
    async def upload_source_async(
        project_id: str,
        file: UploadFile = File(...),
        mode: str = Form("auto"),
        priority: int = Form(5),
        locked: bool = Form(False),
    ) -> Dict[str, Any]:
        if not service.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        raw_bytes = await file.read()
        fname = Path(file.filename or "upload.txt").name

        def _work(token, progress):
            token.raise_if_cancelled()
            progress(15.0, f"Staging {fname}")
            with tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td) / fname
                tmp_path.write_bytes(raw_bytes)
                token.raise_if_cancelled()
                progress(45.0, f"Parsing {fname} ({mode})")
                src = service.add_source(
                    project_id=project_id,
                    file_path=tmp_path,
                    title=Path(fname).stem,
                    mode=mode,
                    priority=priority,
                    locked=locked,
                )
                token.raise_if_cancelled()
                progress(100.0, "Completed")
                return src.model_dump(exclude={"blocks"})

        job = service.jobs.submit("ingest_file", _work)
        return job.to_dict()

    @app.post("/api/tools/compare-parsers")
    async def compare_parsers_upload(file: UploadFile = File(...)) -> Dict[str, Any]:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td) / Path(file.filename or "sample.pdf").name
            tmp_path.write_bytes(await file.read())
            try:
                rep = service.compare_parsers(tmp_path)
                return rep.model_dump()
            except SecurityViolationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/sources/{source_id}")
    def update_source(source_id: str, req: UpdateSourceFlagsRequest) -> Dict[str, Any]:
        try:
            src = service.update_source_flags(
                source_id=source_id,
                enabled=req.enabled,
                locked=req.locked,
                priority=req.priority,
                tags=req.tags,
            )
            return src.model_dump(exclude={"blocks"})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


    @app.get("/api/sources/{source_id}/raw", summary="Serve original local PDF for side-by-side visual evidence verification")
    def get_source_raw_pdf(source_id: str) -> FileResponse:
        pdf_file = uploads_dir / f"{source_id}.pdf"
        if not pdf_file.exists():
            raise HTTPException(status_code=404, detail="Original PDF preview not cached for this source.")
        return FileResponse(pdf_file, media_type="application/pdf")

    @app.delete("/api/sources/{source_id}")
    def delete_source(source_id: str) -> Dict[str, Any]:
        ok = service.delete_source(source_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Source not found")
        return {"deleted": True, "source_id": source_id}

    # ---------- Quality, Chunks, Search, Dedup, Budget, Compression, Conflicts ----------
    @app.get("/api/projects/{project_id}/quality")
    def get_quality(project_id: str, source_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return [r.model_dump() for r in service.get_quality_reports(project_id, source_id=source_id)]

    @app.get("/api/projects/{project_id}/chunks", summary="List context chunks with pagination & compact AI mode")
    def list_chunks(
        project_id: str,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        compact: bool = False,
        max_chars: Optional[int] = Query(None, ge=20, le=20000),
    ) -> JSONResponse:
        proj, _ = _resolve_project_or_404(project_id)
        all_chunks = service.list_chunks(proj.project_id)
        sliced = all_chunks[offset : offset + limit]
        items = []
        for c in sliced:
            txt = c.text[:max_chars] + ("…" if max_chars and len(c.text) > max_chars else "")
            if compact:
                items.append({
                    "chunk_id": c.chunk_id,
                    "source_id": c.source_id,
                    "source_title": c.source_title,
                    "locator": c.provenance.format_locator(),
                    "token_count": c.token_count,
                    "text": txt,
                })
            else:
                d = c.model_dump()
                d["text"] = txt
                items.append(d)
        return JSONResponse(
            content=items,
            headers={"X-Total-Count": str(len(all_chunks)), "X-Returned-Count": str(len(items))},
        )

    @app.get("/api/projects/{project_id}/search")
    def search_chunks(project_id: str, q: str = Query(...), limit: int = 10) -> List[Dict[str, Any]]:
        return [c.model_dump() for c in service.search_context(project_id, query=q, limit=limit)]

    @app.get("/api/projects/{project_id}/dedup")
    def get_dedup(
        project_id: str,
        threshold: float = 0.82,
        policy: str = "keep_latest",
        remove_boilerplate: bool = True,
    ) -> Dict[str, Any]:
        rep = service.run_deduplication(
            project_id, similarity_threshold=threshold, policy=policy, remove_boilerplate=remove_boilerplate
        )
        return rep.model_dump()

    @app.get("/api/projects/{project_id}/budget", summary="Model-aware token budget (supports fuzzy profile aliases like 'claude', 'gpt4', 'gemini')")
    def get_budget(
        project_id: str,
        profile_id: Optional[str] = None,
        custom_window: Optional[int] = None,
    ) -> Dict[str, Any]:
        proj, _ = _resolve_project_or_404(project_id)
        resolved_pid, _, _ = resolve_profile_id(profile_id, default=proj.target_profile)
        rep = service.get_token_budget(proj.project_id, profile_id=resolved_pid, custom_window=custom_window)
        return rep.model_dump()

    @app.post("/api/projects/{project_id}/compression")
    def run_compression(project_id: str, req: CompressionRequest) -> Dict[str, Any]:
        try:
            res = service.run_compression(
                project_id=project_id,
                strategies=req.strategies,
                profile_id=req.profile_id,
                relevance_query=req.relevance_query,
                similarity_threshold=req.similarity_threshold,
            )
            return {
                "strategies_applied": res["strategies_applied"],
                "full_pack_stats": res["full_pack_stats"],
                "optimized_pack_stats": res["optimized_pack_stats"],
                "filtered_out_count": res["filtered_out_count"],
                "filtered_out_preview": res["filtered_out_preview"],
                "optimized_chunks": [c.model_dump() for c in res["optimized_chunks"][:50]],
            }
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/conflicts")
    def get_conflicts(project_id: str) -> List[Dict[str, Any]]:
        return [c.model_dump() for c in service.detect_conflicts(project_id)]

    # ---------- Versioning ----------
    @app.post("/api/projects/{project_id}/versions")
    def create_snapshot(project_id: str, req: SnapshotRequest) -> Dict[str, Any]:
        ver = service.snapshot_version(project_id, label=req.label)
        return ver.model_dump()

    @app.get("/api/projects/{project_id}/versions")
    def list_versions(project_id: str) -> List[Dict[str, Any]]:
        return [v.model_dump() for v in service.list_versions(project_id)]

    @app.get("/api/projects/{project_id}/versions/diff")
    def diff_versions(project_id: str, from_version: int, to_version: int) -> Dict[str, Any]:
        try:
            return service.compare_versions(project_id, from_version, to_version).model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ---------- Test Suite ----------
    @app.post("/api/projects/{project_id}/tests")
    def add_test_case(project_id: str, case: ContextTestCase) -> Dict[str, Any]:
        return service.add_test_case(project_id, case).model_dump()

    @app.get("/api/projects/{project_id}/tests")
    def list_test_cases(project_id: str) -> List[Dict[str, Any]]:
        return [c.model_dump() for c in service.list_test_cases(project_id)]

    @app.post("/api/projects/{project_id}/tests/run")
    def run_tests(project_id: str) -> List[Dict[str, Any]]:
        return [r.model_dump() for r in service.run_tests(project_id)]

    # ---------- Context Pack Export ----------
    @app.get("/api/projects/{project_id}/export", summary="Export Context Pack (supports fuzzy fmt/variant/profile aliases)")
    def export_pack(
        project_id: str,
        fmt: str = Query("zip"),
        variant: str = Query("full"),
        profile_id: Optional[str] = None,
        fit_budget: bool = False,
        sanitize_secrets: bool = True,
    ) -> Response:
        proj, _ = _resolve_project_or_404(project_id)
        resolved_fmt, _ = resolve_export_format(fmt)
        if not resolved_fmt:
            raise HTTPException(
                status_code=400,
                detail=build_ai_error(
                    error_code="INVALID_EXPORT_FORMAT",
                    message=f"Unsupported export format '{fmt}'.",
                    hint="Use one of the valid export formats or aliases (e.g., zip, md/markdown, jsonl/rag, csv, manifest/json).",
                    valid_options=["zip", "md", "jsonl", "csv", "manifest"],
                ),
            )
        resolved_var, _ = resolve_pack_variant(variant)
        if not resolved_var:
            raise HTTPException(
                status_code=400,
                detail=build_ai_error(
                    error_code="INVALID_PACK_VARIANT",
                    message=f"Unsupported pack variant '{variant}'.",
                    hint="Use 'full' (or 'raw') or 'optimized' (or 'compact').",
                    valid_options=["full", "optimized"],
                ),
            )
        resolved_pid, _, _ = resolve_profile_id(profile_id, default=proj.target_profile)
        fmt = resolved_fmt
        project_id = proj.project_id
        try:
            kwargs = {
                "pack_variant": resolved_var,
                "profile_id": resolved_pid,
                "fit_budget": fit_budget,
                "sanitize_secrets": sanitize_secrets,
            }
            if fmt == "zip":
                data = service.export_zip(project_id, **kwargs)
                return Response(
                    content=data,
                    media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="context-pack-{project_id}.zip"'},
                )
            if fmt == "md":
                _, files, _ = service.build_context_pack(project_id, **kwargs)
                return PlainTextResponse(content=files["context.md"], media_type="text/markdown")
            if fmt == "jsonl":
                return PlainTextResponse(content=service.export_jsonl(project_id, **kwargs), media_type="application/x-ndjson")
            if fmt == "csv":
                return PlainTextResponse(content=service.export_csv(project_id, **kwargs), media_type="text/csv")
            manifest, files, _ = service.build_context_pack(project_id, **kwargs)
            return JSONResponse({"manifest": manifest.model_dump(), "files": sorted(files.keys())})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ---------- Static Web Studio & SEO Tool Pages ----------
    base_res = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    web_dir = base_res / "apps" / "web"
    if web_dir.exists():
        # Clean SEO routes mapping to dedicated interactive tool pages
        seo_routes = [
            "pdf-to-markdown",
            "pdf-to-text",
            "url-to-markdown",
            "youtube-transcript-generator",
            "llm-token-counter",
            "json-formatter",
            "text-chunker",
            "docx-to-markdown",
            "markdown-to-pdf",
            "website-to-markdown",
        ]
        for slug in seo_routes:
            tool_file = web_dir / "tools" / f"{slug}.html"

            def _make_handler(path: Path):
                def _handler():
                    if path.exists():
                        return FileResponse(path)
                    raise HTTPException(status_code=404, detail="Tool page not found")
                return _handler

            app.add_api_route(f"/{slug}", _make_handler(tool_file), methods=["GET"])

        guide_file = web_dir / "guide.html"
        app.add_api_route("/guide", lambda: FileResponse(guide_file), methods=["GET"])
        app.mount("/", StaticFiles(directory=str(web_dir), html=True), name="web")

    return app


app = create_app()
