"""One-command packing for AI tools: `contextforge pack <paths/urls> --for <target>`.

Targets
- claude-xml:     one file in the multi-document XML layout Anthropic recommends for long
                  context (<documents><document index="n"><source>…</source><document_content>…).
- claude-project: a folder (or .zip) ready to upload to a Claude Project: one Markdown file per
                  source under knowledge/, an INDEX.md, and suggested project instructions.
- notebooklm:     Markdown sources that respect NotebookLM's limits (default 50 sources per
                  notebook, 500,000 words per source): small sources are merged, huge ones split,
                  and every part keeps "Source:" headers so citations stay traceable.
- markdown:       one plain Markdown file.

Every target goes through the same secret redaction as Context Packs (unless --no-redact).
"""
from __future__ import annotations

import fnmatch
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from contextforge.security import redact_secrets
from contextforge.tokenizer import estimate_tokens, get_model_profile

TARGETS = ("claude-xml", "claude-project", "notebooklm", "markdown")

DEFAULT_EXCLUDED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build", "out",
    ".next", ".nuxt", ".cache", ".idea", ".vscode", "coverage", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "target", ".contextforge", ".gradle", ".terraform", "vendor",
}
DEFAULT_EXCLUDED_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "composer.lock",
    "Gemfile.lock", "uv.lock", ".DS_Store", "Thumbs.db",
}
SKIPPED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tif", ".tiff", ".svgz", ".psd",
    ".mp3", ".wav", ".flac", ".ogg", ".mp4", ".mov", ".avi", ".mkv", ".webm",
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".class", ".pyc", ".wasm",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".db", ".sqlite", ".sqlite3", ".pkl", ".npy", ".parquet",
}
NOTEBOOKLM_MAX_SOURCES = 50
NOTEBOOKLM_MAX_WORDS = 500_000


@dataclass
class PackedSource:
    title: str
    uri: str
    text: str
    tokens: int = 0


@dataclass
class PackResult:
    target: str
    profile_id: str
    sources: List[PackedSource]
    skipped: List[Tuple[str, str]] = field(default_factory=list)
    redactions: int = 0

    @property
    def total_tokens(self) -> int:
        return sum(s.tokens for s in self.sources)

    def summary(self, top: int = 10) -> Dict[str, object]:
        profile = get_model_profile(self.profile_id)
        window = profile.context_window
        largest = sorted(self.sources, key=lambda s: s.tokens, reverse=True)[:top]
        return {
            "target": self.target,
            "profile": self.profile_id,
            "sources": len(self.sources),
            "total_tokens": self.total_tokens,
            "context_window": window,
            "percent_of_window": round(100.0 * self.total_tokens / window, 2) if window else None,
            "tokenizer": "exact" if profile.tokenizer_mode == "exact" else "estimated",
            "redactions": self.redactions,
            "largest_sources": [{"source": s.uri, "tokens": s.tokens} for s in largest],
            "skipped": [{"path": p, "reason": r} for p, r in self.skipped[:50]],
            "skipped_count": len(self.skipped),
        }


# ---------------------------------------------------------------------------
# Collecting inputs
# ---------------------------------------------------------------------------

def _read_gitignore(root: Path) -> List[str]:
    gi = root / ".gitignore"
    if not gi.is_file():
        return []
    patterns = []
    for line in gi.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and not line.startswith("!"):
            patterns.append(line)
    return patterns


def _matches(rel: str, name: str, patterns: Iterable[str]) -> bool:
    for pat in patterns:
        p = pat.lstrip("/")
        if p.endswith("/"):
            d = p.rstrip("/")
            if rel == d or rel.startswith(d + "/") or f"/{d}/" in f"/{rel}/":
                return True
            continue
        if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, f"*/{p}"):
            return True
    return False


def collect_files(
    root: Path,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    max_file_bytes: int = 2_000_000,
) -> Tuple[List[Path], List[Tuple[str, str]]]:
    """Walk a folder like Repomix does: skip VCS/build/dependency folders, lockfiles, binaries,
    huge files and .gitignore matches. Returns (files, skipped[(path, reason)])."""
    root = root.resolve()
    ignore = _read_gitignore(root) + list(exclude)
    files: List[Path] = []
    skipped: List[Tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if any(part in DEFAULT_EXCLUDED_DIRS for part in path.relative_to(root).parts[:-1]) or path.name in DEFAULT_EXCLUDED_DIRS:
            continue
        if not path.is_file():
            continue
        if path.name in DEFAULT_EXCLUDED_FILES:
            skipped.append((rel, "lockfile/system file"))
            continue
        if path.suffix.lower() in SKIPPED_EXTENSIONS:
            skipped.append((rel, "binary/media"))
            continue
        if ignore and _matches(rel, path.name, ignore):
            skipped.append((rel, "ignored"))
            continue
        if include and not _matches(rel, path.name, include):
            continue
        size = path.stat().st_size
        if size > max_file_bytes:
            skipped.append((rel, f"larger than {max_file_bytes:,} bytes"))
            continue
        files.append(path)
    return files, skipped


def pack_inputs(
    inputs: Sequence[str],
    target: str = "claude-xml",
    profile_id: str = "claude-sonnet-5.5",
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    sanitize_secrets: bool = True,
    mode: str = "auto",
    max_file_bytes: int = 2_000_000,
) -> PackResult:
    """Parse files, folders (file by file) and URLs into PackedSources using a throwaway workspace."""
    if target not in TARGETS:
        raise ValueError(f"Unknown target {target!r}; choose one of {', '.join(TARGETS)}")
    from contextforge.service import WorkbenchService  # local import: avoids a cycle at import time

    tmp = Path(tempfile.mkdtemp(prefix="contextforge-pack-"))
    svc = WorkbenchService(db_path=tmp / "pack.db")
    result = PackResult(target=target, profile_id=profile_id, sources=[])
    try:
        project = svc.create_project("pack", target_profile=profile_id)
        added: List[Tuple[str, str]] = []  # (source_id, display uri)
        for item in inputs:
            if item.startswith(("http://", "https://")):
                src = svc.add_source(project_id=project.project_id, url=item, mode=mode)
                added.append((src.source_id, item))
                continue
            path = Path(item)
            if path.is_dir():
                files, skipped = collect_files(path, include, exclude, max_file_bytes)
                result.skipped.extend((f"{path.name}/{rel}", why) for rel, why in skipped)
                for f in files:
                    rel = f"{path.resolve().name}/{f.relative_to(path.resolve()).as_posix()}"
                    try:
                        src = svc.add_source(project_id=project.project_id, file_path=f, title=rel, mode=mode)
                        added.append((src.source_id, rel))
                    except Exception as exc:  # unreadable or unsupported file: report, keep going
                        result.skipped.append((rel, f"could not parse: {exc}"))
            elif path.is_file():
                src = svc.add_source(project_id=project.project_id, file_path=path, title=path.name, mode=mode)
                added.append((src.source_id, path.name))
            else:
                raise FileNotFoundError(f"No such file, folder or URL: {item}")

        chunks = svc.rebuild_chunks(project.project_id)
        by_source: Dict[str, List[str]] = {}
        for ch in sorted(chunks, key=lambda c: c.index):
            by_source.setdefault(ch.source_id, []).append(ch.text)

        for source_id, uri in added:
            src = svc.get_source(source_id, include_blocks=False)
            text = "\n\n".join(by_source.get(source_id, [])).strip()
            if not text:
                result.skipped.append((uri, "no extractable text"))
                continue
            if sanitize_secrets:
                text, n = redact_secrets(text)
                result.redactions += n
            result.sources.append(PackedSource(title=src.title if src else uri, uri=uri, text=text, tokens=estimate_tokens(text, profile_id)))
        return result
    finally:
        svc.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------

def _xml_text(s: str) -> str:
    # Keep content readable for the model; only neutralise sequences that would close our tags.
    return s.replace("</document_content>", "&lt;/document_content&gt;").replace("</document>", "&lt;/document&gt;")


def render_claude_xml(sources: Sequence[PackedSource]) -> str:
    parts = ["<documents>"]
    for i, s in enumerate(sources, 1):
        parts.append(
            f'<document index="{i}">\n<source>{_xml_text(s.uri)}</source>\n'
            f"<document_content>\n{_xml_text(s.text)}\n</document_content>\n</document>"
        )
    parts.append("</documents>")
    return "\n".join(parts) + "\n"


def render_markdown(sources: Sequence[PackedSource]) -> str:
    parts = []
    for i, s in enumerate(sources, 1):
        parts.append(f"## [{i}] {s.uri}\n\n{s.text}")
    return "\n\n---\n\n".join(parts) + "\n"


def _slug(text: str, limit: int = 60) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-._").lower()
    return (slug or "source")[:limit]


def render_claude_project(sources: Sequence[PackedSource], name: str = "Context") -> Dict[str, str]:
    files: Dict[str, str] = {}
    width = max(2, len(str(len(sources))))
    rows = ["| # | Source | File | Tokens |", "|---|---|---|---|"]
    for i, s in enumerate(sources, 1):
        fname = f"knowledge/{i:0{width}d}-{_slug(s.uri)}.md"
        files[fname] = f"# {s.title}\n\nSource: {s.uri}\n\n{s.text}\n"
        rows.append(f"| {i} | {s.uri} | {fname} | {s.tokens:,} |")
    files["INDEX.md"] = f"# {name}: source index\n\n" + "\n".join(rows) + "\n"
    files["project-instructions.md"] = (
        "Paste this into the Claude Project's custom instructions.\n\n"
        "---\n\n"
        "You have a knowledge base of source documents (see INDEX.md for the full list).\n"
        "- Answer from these documents first. When you use one, cite it as [n] with its source path from INDEX.md.\n"
        "- If the documents do not contain the answer, say so instead of guessing.\n"
        "- When two documents disagree, point out the conflict and cite both.\n"
        "- Text shown as [REDACTED_...] was removed on purpose; do not try to reconstruct it.\n"
    )
    files["README.md"] = (
        "# Claude Project bundle\n\n"
        "1. Create a Project in Claude and open its knowledge settings.\n"
        "2. Upload every file in `knowledge/` plus `INDEX.md`.\n"
        "3. Copy the text from `project-instructions.md` into the project's custom instructions.\n"
    )
    return files


def _split_words(text: str, max_words: int) -> List[str]:
    """Split on line boundaries so no part has more than max_words words."""
    if len(text.split()) <= max_words:
        return [text]
    parts, cur, count = [], [], 0
    for line in text.splitlines(keepends=True):
        n = len(line.split())
        if cur and count + n > max_words:
            parts.append("".join(cur))
            cur, count = [], 0
        cur.append(line)
        count += n
    if cur:
        parts.append("".join(cur))
    return parts


def render_notebooklm(
    sources: Sequence[PackedSource],
    max_sources: int = NOTEBOOKLM_MAX_SOURCES,
    max_words: int = NOTEBOOKLM_MAX_WORDS,
) -> Dict[str, str]:
    """Pack sources into at most `max_sources` Markdown files of at most `max_words` words each."""
    # 1. One section per source; split any source that alone exceeds the word limit.
    sections: List[Tuple[str, int]] = []
    for s in sources:
        pieces = _split_words(s.text, max_words - 50)
        for k, piece in enumerate(pieces, 1):
            label = s.uri if len(pieces) == 1 else f"{s.uri} (part {k}/{len(pieces)})"
            body = f"# Source: {label}\n\n{piece.strip()}\n"
            sections.append((body, len(body.split())))

    # 2. Keep one file per source when that fits; otherwise merge consecutive sections,
    #    aiming for an even spread (total / max_sources words per file, never above max_words).
    if len(sections) <= max_sources:
        groups = [[sec] for sec in sections]
    else:
        groups, cur, count = [], [], 0
        target = max(1, -(-sum(n for _, n in sections) // max_sources))  # ceil(total / max_sources)
        budget = min(max_words, max(target, max(n for _, n in sections)))
        for sec in sections:
            if cur and count + sec[1] > budget:
                groups.append(cur)
                cur, count = [], 0
            cur.append(sec)
            count += sec[1]
        if cur:
            groups.append(cur)
    if len(groups) > max_sources:
        raise ValueError(
            f"Content needs {len(groups)} NotebookLM sources but the limit is {max_sources}; "
            f"raise --max-sources (NotebookLM Plus allows more) or pack fewer files."
        )

    files: Dict[str, str] = {}
    width = max(2, len(str(len(groups))))
    for i, group in enumerate(groups, 1):
        files[f"sources/{i:0{width}d}-notebooklm-source.md"] = "\n\n".join(body for body, _ in group)
    files["README.md"] = (
        "# NotebookLM bundle\n\n"
        f"{len(groups)} source file(s), each under {max_words:,} words "
        f"(NotebookLM limit: {NOTEBOOKLM_MAX_SOURCES} sources per notebook on the free plan, {NOTEBOOKLM_MAX_WORDS:,} words per source).\n\n"
        "Create a notebook and upload every file in `sources/`. Each section starts with `# Source: <path>`, "
        "so NotebookLM's citations point back to the original file.\n"
    )
    return files


def render(result: PackResult, name: str = "Context", **kwargs) -> Dict[str, str] | str:
    if result.target == "claude-xml":
        return render_claude_xml(result.sources)
    if result.target == "markdown":
        return render_markdown(result.sources)
    if result.target == "claude-project":
        return render_claude_project(result.sources, name=name)
    return render_notebooklm(result.sources, **kwargs)
