"""Innovation 9: Context Versioning & Snapshot Diff Engine."""

from __future__ import annotations

from typing import Any, Dict, List

from contextforge.models import (
    ContextChunk,
    ProjectVersion,
    SourceRecord,
    VersionDiffReport,
    content_sha256,
)


def create_version_snapshot(
    project_id: str,
    version_number: int,
    sources: List[SourceRecord],
    chunks: List[ContextChunk],
    label: str = "",
) -> ProjectVersion:
    enabled = [s for s in sources if s.enabled]
    source_hashes: Dict[str, str] = {}
    source_titles: Dict[str, str] = {}
    section_hashes: Dict[str, Dict[str, str]] = {}

    for src in enabled:
        source_hashes[src.source_id] = src.content_hash or content_sha256("\n".join(b.text for b in src.blocks))[:16]
        source_titles[src.source_id] = src.title
        sec_map: Dict[str, List[str]] = {}
        for blk in src.blocks:
            sec = " > ".join(blk.provenance.heading_path) or "Root"
            sec_map.setdefault(sec, []).append(blk.text)
        section_hashes[src.source_id] = {
            sec: content_sha256("\n".join(txts))[:16] for sec, txts in sec_map.items()
        }

    total_tokens = sum(c.token_count for c in chunks)
    return ProjectVersion(
        project_id=project_id,
        version_number=version_number,
        label=label or f"v{version_number}",
        is_active=True,
        source_count=len(enabled),
        chunk_count=len(chunks),
        total_tokens=total_tokens,
        source_hashes=source_hashes,
        source_titles=source_titles,
        section_hashes=section_hashes,
    )


def diff_versions(v_from: ProjectVersion, v_to: ProjectVersion) -> VersionDiffReport:
    from_ids = set(v_from.source_hashes.keys())
    to_ids = set(v_to.source_hashes.keys())

    added = [
        {"source_id": sid, "title": v_to.source_titles.get(sid, sid)}
        for sid in sorted(to_ids - from_ids)
    ]
    removed = [
        {"source_id": sid, "title": v_from.source_titles.get(sid, sid)}
        for sid in sorted(from_ids - to_ids)
    ]

    changed: List[Dict[str, Any]] = []
    for sid in sorted(from_ids & to_ids):
        if v_from.source_hashes[sid] != v_to.source_hashes[sid]:
            old_secs = v_from.section_hashes.get(sid, {})
            new_secs = v_to.section_hashes.get(sid, {})
            added_secs = sorted(set(new_secs.keys()) - set(old_secs.keys()))
            removed_secs = sorted(set(old_secs.keys()) - set(new_secs.keys()))
            modified_secs = sorted(
                sec for sec in (set(old_secs.keys()) & set(new_secs.keys())) if old_secs[sec] != new_secs[sec]
            )
            changed.append(
                {
                    "source_id": sid,
                    "title": v_to.source_titles.get(sid, sid),
                    "added_sections": added_secs,
                    "removed_sections": removed_secs,
                    "modified_sections": modified_secs,
                }
            )

    token_delta = v_to.total_tokens - v_from.total_tokens
    chunk_delta = v_to.chunk_count - v_from.chunk_count
    summary = (
        f"v{v_from.version_number} → v{v_to.version_number}: "
        f"+{len(added)} added, -{len(removed)} removed, ~{len(changed)} modified source(s); "
        f"token delta {token_delta:+,}, chunk delta {chunk_delta:+,}."
    )
    return VersionDiffReport(
        project_id=v_to.project_id,
        from_version=v_from.version_number,
        to_version=v_to.version_number,
        added_sources=added,
        removed_sources=removed,
        changed_sources=changed,
        token_delta=token_delta,
        chunk_delta=chunk_delta,
        summary=summary,
    )
