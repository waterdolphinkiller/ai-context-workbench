# Security Policy

## Local-First Security Architecture

AI Context Workbench (ContextForge) is designed for sensitive documents (financial reports, contracts, internal docs, codebases):

- **SSRF Protection (`contextforge/security.py`)**: All external URL fetches validate scheme (`http`/`https` only), block `localhost`, `.local`, `.internal`, cloud metadata IPs (`169.254.169.254`), and private/loopback/link-local IP ranges on every redirect hop.
- **Archive Bomb Protection**: ZIP and Office archives (`.docx`, `.xlsx`, `.pptx`) are checked for path traversal (`..` or absolute paths), max uncompressed size (250 MB), max entry count (5,000), max nesting depth (20), and max compression ratio (100x).
- **Secret Redaction**: Context Pack exports automatically scan and redact common API keys, PATs, Bearer tokens, and private key blocks before writing output files.
- **Read-Only MCP Sandbox**: The MCP server exposes read-only tools only, supports explicit `--project` allowlists, never runs arbitrary shell commands, and returns bounded slices.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on `waterdolphinkiller/ai-context-workbench` rather than opening a public issue.
