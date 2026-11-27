"""AI-Native API Ergonomics: Self-Healing Errors, Fuzzy Input Resolution, and One-Shot Prompt-Ready Context Assembly."""

from __future__ import annotations

import difflib
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from contextforge.models import ConflictItem, ContextChunk
from contextforge.security import redact_secrets
from contextforge.tokenizer import MODEL_PROFILES, estimate_tokens

PROFILE_ALIASES: Dict[str, str] = {
    "claude": "claude-sonnet-5.5",
    "sonnet": "claude-sonnet-5.5",
    "claude-sonnet": "claude-sonnet-5.5",
    "claude-sonnet-4": "claude-sonnet-5.5",
    "claude-5.5": "claude-sonnet-5.5",
    "fable": "claude-sonnet-5.5",
    "anthropic": "claude-sonnet-5.5",
    "gpt": "gpt-6.2",
    "gpt4": "gpt-6.2",
    "gpt4o": "gpt-6.2",
    "gpt-4o": "gpt-6.2",
    "gpt6": "gpt-6.2",
    "gpt-6": "gpt-6.2",
    "gpt-6.2": "gpt-6.2",
    "chatgpt": "gpt-6.2",
    "openai": "gpt-6.2",
    "gemini": "gemini-4-neon",
    "gemini-pro": "gemini-4-neon",
    "gemini-2.5-pro": "gemini-4-neon",
    "gemini-4": "gemini-4-neon",
    "google": "gemini-4-neon",
    "llama": "llama-3-local-8k",
    "ollama": "llama-3-local-8k",
    "local": "llama-3-local-8k",
    "local-8k": "llama-3-local-8k",
    "local-32k": "llama-3-local-32k",
    "ollama-32k": "llama-3-local-32k",
    "custom": "custom-100k",
}

FORMAT_ALIASES: Dict[str, str] = {
    "zip": "zip",
    "bundle": "zip",
    "archive": "zip",
    "md": "md",
    "markdown": "md",
    "text": "md",
    "jsonl": "jsonl",
    "ndjson": "jsonl",
    "rag": "jsonl",
    "csv": "csv",
    "table": "csv",
    "manifest": "manifest",
    "json": "manifest",
}

VARIANT_ALIASES: Dict[str, str] = {
    "full": "full",
    "raw": "full",
    "complete": "full",
    "all": "full",
    "optimized": "optimized",
    "opt": "optimized",
    "compact": "optimized",
    "compressed": "optimized",
    "clean": "optimized",
}


def build_ai_error(
    error_code: str,
    message: str,
    hint: str,
    valid_options: Optional[List[str]] = None,
    suggested_next_call: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Structured self-healing error payload designed for AI Agent recovery."""
    payload: Dict[str, Any] = {
        "error_code": error_code,
        "message": message,
        "hint": hint,
    }
    if valid_options is not None:
        payload["valid_options"] = valid_options
    if suggested_next_call is not None:
        payload["suggested_next_call"] = suggested_next_call
    return payload


def resolve_profile_id(raw: Optional[str], default: str = "claude-sonnet-5.5") -> Tuple[str, bool, Optional[str]]:
    if not raw or not raw.strip():
        return default, False, None
    key = raw.strip().lower().replace("_", "-")
    if key in MODEL_PROFILES:
        return key, False, None
    if key in PROFILE_ALIASES:
        resolved = PROFILE_ALIASES[key]
        return resolved, True, f"Fuzzy-matched profile '{raw}' -> '{resolved}'."
    matches = difflib.get_close_matches(key, list(MODEL_PROFILES.keys()), n=1, cutoff=0.5)
    if matches:
        return matches[0], True, f"Fuzzy-matched profile '{raw}' -> '{matches[0]}'."
    return default, True, f"Unrecognized profile '{raw}'; fell back to '{default}'. Valid profiles: {list(MODEL_PROFILES.keys())}"


def resolve_export_format(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    if not raw:
        return "zip", False
    key = raw.strip().lower()
    if key in FORMAT_ALIASES:
        resolved = FORMAT_ALIASES[key]
        return resolved, resolved != key
    return None, False


def resolve_pack_variant(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    if not raw:
        return "full", False
    key = raw.strip().lower()
    if key in VARIANT_ALIASES:
        resolved = VARIANT_ALIASES[key]
        return resolved, resolved != key
    return None, False


def format_prompt_ready_context(
    project_name: str,
    query: str,
    chunks: List[ContextChunk],
    conflicts: List[ConflictItem],
    max_tokens: int,
    profile_id: str,
    output_format: str = "xml",  # xml | markdown | json
    sanitize_secrets: bool = True,
) -> Dict[str, Any]:
    """Pack top chunks strictly within max_tokens and emit prompt-ready XML/Markdown/JSON with citations."""
    selected: List[Dict[str, Any]] = []
    tokens_used = 0
    truncated = False
    total_redactions = 0

    for idx, ch in enumerate(chunks, start=1):
        txt = ch.text
        if sanitize_secrets:
            txt, n = redact_secrets(txt)
            total_redactions += n
        tok = estimate_tokens(txt, profile_id=profile_id)
        if selected and tokens_used + tok > max_tokens:
            truncated = True
            break
        # If single first chunk exceeds max_tokens, hard-trim safely
        if not selected and tok > max_tokens:
            max_chars = max(200, int(max_tokens * 3.5))
            txt = txt[:max_chars] + "\n...[truncated to fit max_tokens]"
            tok = estimate_tokens(txt, profile_id=profile_id)
            truncated = True
        tokens_used += tok
        selected.append(
            {
                "ref": f"[{idx}]",
                "chunk_id": ch.chunk_id,
                "source_id": ch.source_id,
                "source_title": ch.source_title,
                "source_type": ch.source_type.value,
                "locator": ch.provenance.format_locator(),
                "heading_path": ch.heading_path,
                "token_count": tok,
                "text": txt,
            }
        )

    conflict_notes = [
        {
            "topic": c.topic,
            "claim_a": f"{c.claim_a} ({c.source_a_title}, updated: {c.source_a_updated})",
            "claim_b": f"{c.claim_b} ({c.source_b_title}, updated: {c.source_b_updated})",
            "status": c.status,
        }
        for c in conflicts[:10]
    ]

    fmt = output_format.strip().lower()
    if fmt == "xml":
        xml_parts = [f'<context_pack project="{xml_escape(project_name)}" query="{xml_escape(query)}" tokens_used="{tokens_used}">']
        for item in selected:
            xml_parts.append(
                f'  <chunk ref="{item["ref"]}" id="{xml_escape(item["chunk_id"])}" '
                f'source="{xml_escape(item["source_title"])}" locator="{xml_escape(item["locator"])}">\n'
                f'{xml_escape(item["text"])}\n  </chunk>'
            )
        if conflict_notes:
            xml_parts.append("  <conflicts_requiring_review>")
            for cn in conflict_notes:
                xml_parts.append(
                    f'    <conflict topic="{xml_escape(cn["topic"])}" status="{xml_escape(cn["status"])}">'
                    f'{xml_escape(cn["claim_a"])} vs {xml_escape(cn["claim_b"])}</conflict>'
                )
            xml_parts.append("  </conflicts_requiring_review>")
        xml_parts.append("</context_pack>")
        prompt_text = "\n".join(xml_parts)
    elif fmt == "markdown":
        md_parts = [f"# Context Query: {query}", f"_Project: {project_name} | Tokens: {tokens_used}/{max_tokens}_", ""]
        for item in selected:
            md_parts.append(f"## {item['ref']} {item['source_title']} (`{item['chunk_id']}` · {item['locator']})")
            md_parts.append(item["text"])
            md_parts.append("")
        if conflict_notes:
            md_parts.append("## Potential Conflicts (Needs Review)")
            for cn in conflict_notes:
                md_parts.append(f"- **{cn['topic']}**: {cn['claim_a']} vs {cn['claim_b']}")
        prompt_text = "\n".join(md_parts).strip()
    else:
        prompt_text = ""

    return {
        "project_name": project_name,
        "query": query,
        "output_format": fmt,
        "tokens_used": tokens_used,
        "max_tokens": max_tokens,
        "truncated": truncated,
        "redactions_applied": total_redactions,
        "chunk_count": len(selected),
        "citations": [
            {"ref": s["ref"], "chunk_id": s["chunk_id"], "source_id": s["source_id"], "source_title": s["source_title"], "locator": s["locator"]}
            for s in selected
        ],
        "conflicts": conflict_notes,
        "chunks": selected,
        "prompt_context": prompt_text,
    }
