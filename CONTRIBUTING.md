# Contributing to AI Context Workbench (ContextForge)

Thank you for contributing to ContextForge!

## Development Setup

```bash
git clone https://github.com/waterdolphinkiller/ai-context-workbench.git
cd ai-context-workbench
pip install -e ".[dev]"
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

## Core Principles
1. **Local-first by default**: Never send user document content to remote APIs without explicit opt-in.
2. **Provenance is mandatory**: Every parser adapter must populate `Provenance` (`source_id`, `original_uri`, and format-specific coordinates like `page`, `sheet_name`, `slide_number`, `timestamp_start`, or `line_start`).
3. **Transparent metrics**: Never disguise estimated token counts as exact counts or hide extraction warnings behind an opaque score.
4. **Tests required**: Add unit tests in `tests/` and verify `python3 -m unittest discover -s tests -v` passes before opening a PR.
