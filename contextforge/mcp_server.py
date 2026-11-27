"""Standards-Compliant JSON-RPC 2.0 stdio Model Context Protocol (MCP) Server.

Exposes all 9 planned read-only ContextForge tools:
1. list_projects
2. list_sources
3. search_context
4. get_context_chunk
5. get_source_metadata
6. get_source_location
7. build_context_pack
8. compare_context_versions
9. get_extraction_report

Security boundaries:
- Read-only by default (no arbitrary shell, no filesystem writes outside authorized DB)
- Project allowlist enforcement (`allowed_projects`)
- Returns bounded slices + exact source provenance IDs and locators
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from contextforge import __version__
from contextforge.service import WorkbenchService

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "list_projects",
        "description": "List authorized AI Context Workbench projects with source counts and token totals.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_sources",
        "description": "List all ingested sources in an authorized project along with parser, status, and token counts.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "search_context",
        "description": "Search a project's citation-backed context chunks via SQLite FTS5. Returns bounded snippets with provenance locators.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            "required": ["project_id", "query"],
        },
    },
    {
        "name": "get_context_chunk",
        "description": "Retrieve a single context chunk by chunk_id with full provenance metadata and citations.",
        "inputSchema": {
            "type": "object",
            "properties": {"chunk_id": {"type": "string"}},
            "required": ["chunk_id"],
        },
    },
    {
        "name": "get_source_metadata",
        "description": "Retrieve metadata, parser info, warnings, and timestamps for a specific source_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"source_id": {"type": "string"}},
            "required": ["source_id"],
        },
    },
    {
        "name": "get_source_location",
        "description": "Resolve exact origin coordinates (file, page, slide, sheet, timestamp, heading path) for a chunk_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"chunk_id": {"type": "string"}},
            "required": ["chunk_id"],
        },
    },
    {
        "name": "build_context_pack",
        "description": "Build a read-only Context Pack manifest and summary (full or optimized) for an authorized project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "variant": {"type": "string", "enum": ["full", "optimized"], "default": "optimized"},
                "profile_id": {"type": "string", "default": "claude-sonnet-5.5"},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "compare_context_versions",
        "description": "Compare two saved snapshot versions of a project (added/removed/changed sources and token delta).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "from_version": {"type": "integer"},
                "to_version": {"type": "integer"},
            },
            "required": ["project_id", "from_version", "to_version"],
        },
    },
    {
        "name": "get_extraction_report",
        "description": "Return the 10-point Extraction Quality Scorecard for a project or a specific source.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "source_id": {"type": "string"},
            },
            "required": ["project_id"],
        },
    },
]


class ContextForgeMCPServer:
    """In-process & stdio JSON-RPC 2.0 MCP Server."""

    def __init__(self, service: WorkbenchService, allowed_projects: Optional[List[str]] = None) -> None:
        self.service = service
        self.allowed_projects = set(allowed_projects) if allowed_projects else None

    def _check_project_authorized(self, project_id: str) -> None:
        if self.allowed_projects is not None and project_id not in self.allowed_projects:
            raise PermissionError(f"Access denied: project '{project_id}' is not in the authorized MCP allowlist.")

    def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        # Notifications have no id and expect no response
        if method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "ai-context-workbench-mcp", "version": __version__},
                }
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments") or {}
                payload = self._dispatch_tool(tool_name, arguments)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": False,
                }
            elif method == "ping":
                result = {}
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    def _dispatch_tool(self, name: str, args: Dict[str, Any]) -> Any:
        if name == "list_projects":
            projs = self.service.list_projects()
            if self.allowed_projects is not None:
                projs = [p for p in projs if p.project_id in self.allowed_projects]
            return [p.model_dump() for p in projs]

        if name == "list_sources":
            pid = args["project_id"]
            self._check_project_authorized(pid)
            return [s.model_dump(exclude={"blocks"}) for s in self.service.list_sources(pid, include_blocks=False)]

        if name == "search_context":
            pid = args["project_id"]
            self._check_project_authorized(pid)
            limit = min(20, max(1, int(args.get("limit", 5))))
            chunks = self.service.search_context(pid, args["query"], limit=limit)
            return [
                {
                    "chunk_id": c.chunk_id,
                    "source_id": c.source_id,
                    "source_title": c.source_title,
                    "locator": c.provenance.format_locator(),
                    "heading_path": c.heading_path,
                    "token_count": c.token_count,
                    "text": c.text[:1200],
                }
                for c in chunks
            ]

        if name == "get_context_chunk":
            chunk = self.service.get_chunk(args["chunk_id"])
            if not chunk:
                raise KeyError(f"Chunk not found: {args['chunk_id']}")
            src = self.service.get_source(chunk.source_id, include_blocks=False)
            if src:
                self._check_project_authorized(src.project_id)
            return {
                "chunk_id": chunk.chunk_id,
                "source_id": chunk.source_id,
                "source_title": chunk.source_title,
                "locator": chunk.provenance.format_locator(),
                "provenance": chunk.provenance.model_dump(),
                "token_count": chunk.token_count,
                "text": chunk.text,
            }

        if name == "get_source_metadata":
            src = self.service.get_source(args["source_id"], include_blocks=False)
            if not src:
                raise KeyError(f"Source not found: {args['source_id']}")
            self._check_project_authorized(src.project_id)
            return src.model_dump(exclude={"blocks"})

        if name == "get_source_location":
            chunk = self.service.get_chunk(args["chunk_id"])
            if not chunk:
                raise KeyError(f"Chunk not found: {args['chunk_id']}")
            src = self.service.get_source(chunk.source_id, include_blocks=False)
            if src:
                self._check_project_authorized(src.project_id)
            return {
                "chunk_id": chunk.chunk_id,
                "source_id": chunk.source_id,
                "source_title": chunk.source_title,
                "formatted_locator": chunk.provenance.format_locator(),
                "provenance": chunk.provenance.model_dump(),
            }

        if name == "build_context_pack":
            pid = args["project_id"]
            self._check_project_authorized(pid)
            manifest, files, _ = self.service.build_context_pack(
                project_id=pid,
                pack_variant=args.get("variant", "optimized"),
                profile_id=args.get("profile_id"),
            )
            return {
                "manifest": manifest.model_dump(),
                "files": sorted(files.keys()),
                "readme": files["README.md"],
            }

        if name == "compare_context_versions":
            pid = args["project_id"]
            self._check_project_authorized(pid)
            diff = self.service.compare_versions(pid, int(args["from_version"]), int(args["to_version"]))
            return diff.model_dump()

        if name == "get_extraction_report":
            pid = args["project_id"]
            self._check_project_authorized(pid)
            reps = self.service.get_quality_reports(pid, source_id=args.get("source_id"))
            return [r.model_dump() for r in reps]

        raise ValueError(f"Unknown MCP tool: {name}")


def run_stdio_server(db_path: Path | str, allowed_projects: Optional[List[str]] = None) -> None:
    svc = WorkbenchService(db_path=db_path)
    server = ContextForgeMCPServer(svc, allowed_projects=allowed_projects)
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
                sys.stdout.write(json.dumps(err) + "\n")
                sys.stdout.flush()
                continue
            resp = server.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    finally:
        svc.close()


def main() -> None:
    from contextforge.cli import default_db_path

    run_stdio_server(db_path=default_db_path())


if __name__ == "__main__":
    main()
