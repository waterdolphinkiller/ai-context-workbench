# US Market Launch Kit — AI Context Workbench (ContextForge) v3.0.0

## 1. Hacker News (`Show HN`) Post

**Title:**
`Show HN: ContextForge – Local-first studio to turn PDFs, repos, and URLs into citation-backed AI context packs`

**Body:**
Hi HN,

I built **ContextForge (AI Context Workbench)** because my daily AI workflow wasn't bottlenecked by LLM reasoning — it was bottlenecked by messy inputs: 50-page locked PDFs with repeated headers, conflicting pricing across docs and live websites, accidental API keys/SSNs in exports, and hitting token limits in Claude/Cursor/Ollama.

Instead of another chatbot or single-format converter, ContextForge is a **local-first context preparation studio** that sits upstream of ChatGPT, Claude, Gemini, Cursor, and local LLMs:

- **~95% format coverage out of the box**: PDF (auto-unlocks permission locks + strips repeated headers/footers), DOCX, XLSX, PPTX, streaming CSV/TSV/JSONL, XML/YAML, `.eml`/`.mbox` emails, `.epub`, `.rtf`, `.zip` batch bundles, URLs, YouTube VTT/SRT, and **direct public GitHub repo URLs**.
- **Code AST Skeleton Mode**: strips function bodies down to typed signatures & docstrings (saves 60–70% tokens on large codebases).
- **10-Point Extraction Quality Scorecard**: no opaque "AI Ready Score" — flags empty scanned pages, misaligned tables, encoding issues, and JS SPA shells directly.
- **O(N) 8-Band MinHash-LSH Dedup & Cross-Doc Conflict Detector**: catches conflicting numbers/prices (`$49` vs `$59`) across sources without guessing which one is true.
- **Privacy & Red-Team Guardrails**: 100% local parsing; automatically redacts API keys, JWTs, DB URIs, `.env` secrets, private keys, and US SSNs before export; SSRF-protected URL fetching.
- **1-Click Copy Context + 9-Tool Read-Only MCP Server + Live Folder Watcher**: copy clean Markdown directly to clipboard or connect Cursor/Claude Code via MCP.

Apache-2.0, zero login, runs via double-click macOS `.dmg` / Windows `.exe`, Docker, or `pip install -e . && contextforge serve`.

Repo: https://github.com/waterdolphinkiller/ai-context-workbench

Would love feedback on the Context Pack v1.0 spec and what connectors or parsers you'd want next.

---

## 2. Reddit (`r/LocalLLaMA`, `r/ClaudeAI`, `r/cursor`) Post

**Title:**
`I built a local-first Context Preparation Studio (Apache-2.0): paste a GitHub repo + PDFs, scrub SSNs/API keys, catch doc conflicts, and 1-click copy or serve via MCP`

**Key Bullets:**
- **100% Local-First**: Zero cloud uploads, works offline with Ollama 8K/32K budgets as well as Claude 200K / Gemini 1M.
- **GitHub URL + AST Skeleton Mode**: Paste any public `github.com/owner/repo` URL and compress Python/TS codebases to signatures + docstrings.
- **Live Folder Watcher + 9-Tool MCP**: Keep Cursor / Claude Code synced to your local project folder automatically.
- **Double-Click Installers**: Native macOS `.dmg` and Windows `.exe` built automatically via GitHub Releases (no CLI required).

---

## 3. Free Static Hosting & US Google Search Console (GSC) Checklist
1. Deploy `apps/web/` directly to **Cloudflare Pages** or **GitHub Pages** (zero backend required — Browser Demo + Token Counter + JSON Formatter + Text Chunker + YouTube VTT + Markdown-to-PDF all run 100% client-side).
2. Verify domain ownership in **Google Search Console** and submit `sitemap.xml`.
3. Confirm `/llms.txt` and all 10 standalone tool pages (`/pdf-to-markdown`, `/llm-token-counter`, `/youtube-transcript-generator`, etc.) return `200 OK` with `lang="en-US"`, `canonical`, `og:locale="en_US"`, and valid `Schema.org` JSON-LD.
