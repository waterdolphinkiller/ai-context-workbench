# Open Context Pack Specification v1.0

A **Context Pack** is a portable, model-agnostic, citation-backed directory or ZIP archive designed to be consumed by ChatGPT, Claude, Gemini, Cursor, Local LLMs, RAG pipelines, and MCP servers.

## Standard Directory Layout

```text
context-pack/
├── manifest.json                 # Pack metadata, model profile, token totals, provenance coverage, redaction count
├── README.md                     # Human-readable pack overview & usage guide
├── context.md                    # Unified single-file Markdown with Source Index + citation-tagged chunks
├── sources/
│   └── source-001-<slug>.md      # Per-source Markdown with HTML comment chunk markers
├── chunks/
│   └── chunk-0001.json           # Atomic structured chunk with full Provenance JSON
├── citations/
│   └── source-map.json           # Fast O(1) lookup mapping chunk_id -> exact source locator
└── reports/
    ├── extraction-quality.json   # 10-point Extraction Quality Scorecard per source
    ├── token-budget.json         # Model-aware token budget breakdown & tokenizer disclosure
    ├── conflicts.json            # Cross-source numeric/pricing/parameter conflicts (status: Needs review)
    └── changes.json              # Snapshot version diff report
```

## Pack Variants
- **`full`**: Preserves 100% of enabled source blocks without lossy compression.
- **`optimized`**: Applies non-destructive deduplication, boilerplate stripping, or compression strategies while maintaining full `source-map.json` provenance.
