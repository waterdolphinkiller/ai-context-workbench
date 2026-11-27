"""SSRF-Safe Web & Multi-URL Extractor Adapter (Local Readability + Firecrawl/Crawl4AI Hook)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from contextforge.models import SourceType
from contextforge.parsers.base import ParseResult, ParserAdapter
from contextforge.parsers.office_adapter import NativeOfficeAndCodeAdapter
from contextforge.security import validate_external_url


class WebExtractorAdapter(ParserAdapter):
    """Fetches and extracts clean structured content from external URLs with strict SSRF protection."""

    name = "web-extractor"
    version = "1.0.0"
    supported_types = {SourceType.URL}

    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._html_parser = NativeOfficeAndCodeAdapter()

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
            raise ValueError("WebExtractorAdapter requires a URL.")

        safe_url = validate_external_url(target_url, resolve_dns=True)

        # Allow pre-fetched HTML injection (useful for offline tests or browser-side fetch)
        if raw_text is not None:
            res = self._html_parser._parse_html(source_id, raw_text, safe_url, safe_url, "Unknown")
            res.source_type = SourceType.URL
            res.parser_name = self.name
            res.metadata["url"] = safe_url
            return res

        # SSRF-safe manual redirect handling (validate every hop!)
        headers = {
            "User-Agent": "ContextForge/1.0 (+https://github.com/waterdolphinkiller/ai-context-workbench)"
        }
        current_url = safe_url
        max_redirects = 5
        with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as client:
            for _ in range(max_redirects + 1):
                resp = client.get(current_url, headers=headers)
                if resp.status_code in {301, 302, 303, 307, 308} and "location" in resp.headers:
                    next_url = urljoin(current_url, resp.headers["location"])
                    current_url = validate_external_url(next_url, resolve_dns=True)
                    continue
                resp.raise_for_status()
                html = resp.text
                last_modified = resp.headers.get("last-modified", "Unknown")
                res = self._html_parser._parse_html(source_id, html, current_url, current_url, last_modified)
                res.source_type = SourceType.URL
                res.parser_name = self.name
                res.metadata["url"] = current_url
                res.metadata["status_code"] = resp.status_code
                return res

        raise RuntimeError(f"Too many redirects while fetching {safe_url}")

    def extract_same_domain_links(self, base_url: str, html: str, limit: int = 20) -> List[str]:
        """Extract unique same-origin links for multi-page site crawl collections."""
        parsed_base = urlparse(base_url)
        soup = BeautifulSoup(html, "lxml")
        seen: set[str] = {base_url.rstrip("/")}
        links: List[str] = []
        for a in soup.find_all("a", href=True):
            joined = urljoin(base_url, a["href"]).split("#")[0].rstrip("/")
            p = urlparse(joined)
            if p.scheme in {"http", "https"} and p.netloc == parsed_base.netloc and joined not in seen:
                seen.add(joined)
                links.append(joined)
                if len(links) >= limit:
                    break
        return links

    def crawl_site(
        self,
        start_url: str,
        max_pages: int = 15,
        fetcher: Any = None,
    ) -> List[ParseResult]:
        """SSRF-safe BFS same-domain multi-page crawler for documentation collections."""
        safe_start = validate_external_url(start_url, resolve_dns=(fetcher is None))
        visited: set[str] = set()
        queue: List[str] = [safe_start]
        results: List[ParseResult] = []
        cap = max(1, min(100, max_pages))

        while queue and len(results) < cap:
            cur = queue.pop(0)
            norm = cur.rstrip("/")
            if norm in visited:
                continue
            visited.add(norm)
            try:
                safe_cur = validate_external_url(cur, resolve_dns=(fetcher is None))
                if fetcher is not None:
                    html = fetcher(safe_cur)
                    res = self.parse(source_id=f"crawl-{len(results)+1}", url=safe_cur, raw_text=html)
                else:
                    with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as client:
                        resp = client.get(safe_cur, headers={"User-Agent": "ContextForge/3.1"})
                        resp.raise_for_status()
                        html = resp.text
                    res = self.parse(source_id=f"crawl-{len(results)+1}", url=safe_cur, raw_text=html)
                results.append(res)
                for nxt in self.extract_same_domain_links(safe_cur, html, limit=cap):
                    if nxt.rstrip("/") not in visited:
                        queue.append(nxt)
            except Exception:
                continue
        return results
