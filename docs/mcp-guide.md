# MCP Server & Security Guide

ContextForge includes a standards-compliant JSON-RPC 2.0 stdio Model Context Protocol (MCP) server (`contextforge mcp` or `contextforge-mcp`).

## Available Read-Only Tools (9)

| Tool | Purpose |
|---|---|
| `list_projects` | List authorized projects |
| `list_sources` | List sources, parser metadata, status, and token counts |
| `search_context` | Full-text search via SQLite FTS5 returning bounded chunks + locators |
| `get_context_chunk` | Retrieve a single chunk with full Provenance coordinates |
| `get_source_metadata` | Retrieve source metadata, warnings, and timestamps |
| `get_source_location` | Resolve exact origin coordinates (file, page, slide, sheet, timestamp, lines) |
| `build_context_pack` | Generate a read-only Context Pack manifest and file list |
| `compare_context_versions` | Diff two saved snapshot versions |
| `get_extraction_report` | Return the 10-point Extraction Quality Scorecard |

## Security Controls
- **Read-only by default**: No file writes or shell execution.
- **Project allowlist**: Pass `--project <project_id>` (repeatable) to restrict the server to specific projects.
- **Bounded responses**: `search_context` caps results at 20 chunks and truncates individual snippets so an agent never dumps an entire repository into context accidentally.
