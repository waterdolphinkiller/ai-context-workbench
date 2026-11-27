"""Public GitHub Repository URL Ingestion Adapter (v2.6.0).

Accepts https://github.com/<owner>/<repo> (or /tree/<branch>), validates host strictly
against github.com (SSRF-safe), downloads the public branch archive ZIP via codeload.github.com,
runs ZIP-bomb & path-traversal safety checks, and indexes the codebase with .gitignore filtering
and exact file/line provenance.
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import httpx

from contextforge.models import SourceType
from contextforge.parsers.base import ParseResult, ParserAdapter
from contextforge.parsers.office_adapter import NativeOfficeAndCodeAdapter
from contextforge.security import SecurityViolationError, validate_archive_safety

GITHUB_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/tree/([A-Za-z0-9_./-]+))?/?$"
)


def parse_github_repo_url(url: str) -> Tuple[str, str, Optional[str]]:
    """Parse and strictly validate a public GitHub repository URL. Returns (owner, repo, branch_or_None)."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise SecurityViolationError("GitHub repository URL must use http or https.")
    host = (parsed.hostname or "").lower()
    if host not in {"github.com", "www.github.com"}:
        raise SecurityViolationError(f"Blocked non-GitHub host '{host}'. Only github.com public repositories are allowed.")
    m = GITHUB_URL_RE.match(cleaned)
    if not m:
        raise ValueError(f"Invalid GitHub repository URL format: '{url}'. Expected https://github.com/<owner>/<repo>")
    owner, repo, branch = m.group(1), m.group(2), m.group(3)
    if ".." in owner or ".." in repo or (branch and ".." in branch):
        raise SecurityViolationError("Path traversal sequence detected in GitHub URL.")
    return owner, repo, branch


class GitHubRepoAdapter(ParserAdapter):
    """Fetches and indexes public GitHub repositories directly from a URL."""

    name = "github-repo"
    version = "2.6.0"
    supported_types = {SourceType.CODE_REPO}

    def __init__(self, timeout_seconds: float = 25.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._repo_parser = NativeOfficeAndCodeAdapter()

    def parse(
        self,
        source_id: str,
        file_path: Optional[Path] = None,
        raw_text: Optional[str] = None,
        url: Optional[str] = None,
        source_type: Optional[SourceType] = None,
        original_uri: str = "",
        options: Optional[Dict[str, Any]] = None,
    ) -> ParseResult:
        target_url = url or original_uri
        if not target_url:
            raise ValueError("GitHubRepoAdapter requires a GitHub repository URL.")

        owner, repo, branch = parse_github_repo_url(target_url)
        opts = options or {}
        raw_zip_bytes: Optional[bytes] = opts.get("raw_zip_bytes")
        resolved_branch = branch or "main"

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            zip_path = td_path / f"{repo}.zip"

            if raw_zip_bytes is not None:
                zip_path.write_bytes(raw_zip_bytes)
            else:
                branches_to_try = [branch] if branch else ["main", "master"]
                fetched = False
                last_err = ""
                with httpx.Client(timeout=self.timeout_seconds, follow_redirects=True) as client:
                    for br in branches_to_try:
                        archive_url = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{br}"
                        resp = client.get(archive_url, headers={"User-Agent": "ContextForge/2.6"})
                        if resp.status_code == 200:
                            zip_path.write_bytes(resp.content)
                            resolved_branch = br
                            fetched = True
                            break
                        last_err = f"HTTP {resp.status_code} for branch '{br}'"
                if not fetched:
                    raise RuntimeError(
                        f"Could not download public GitHub repository '{owner}/{repo}' ({last_err}). Verify the repository is public and branch exists."
                    )

            # Enforce ZIP bomb & path traversal safety before extraction
            validate_archive_safety(zip_path)
            extract_dir = td_path / "extracted"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            # GitHub archives contain a single top-level <repo>-<branch>/ directory
            children = [p for p in extract_dir.iterdir() if p.is_dir()]
            repo_root = children[0] if len(children) == 1 else extract_dir

            res = self._repo_parser._parse_code_repo(
                source_id=source_id,
                repo_dir=repo_root,
                uri=f"https://github.com/{owner}/{repo}",
                opts=opts,
            )
            res.title = f"{owner}/{repo}"
            res.parser_name = self.name
            res.parser_version = self.version
            res.metadata.update({"github_owner": owner, "github_repo": repo, "github_branch": resolved_branch})
            return res
