"""v3.1.0 Final Polish Tests: Multi-Page Site Crawler, Interactive Pipeline UI, Conflict Triage, and Desktop Install Guide."""

from __future__ import annotations

import unittest
from pathlib import Path

from contextforge.parsers.web_adapter import WebExtractorAdapter
from contextforge.security import SecurityViolationError


class TestV31FinalPolish(unittest.TestCase):
    def test_same_domain_multi_page_crawler_and_ssrf_guard(self) -> None:
        web = WebExtractorAdapter()
        pages = {
            "https://docs.example.com/": "<html><body><main><h1>Docs Home</h1><p>Welcome.</p><a href='/api'>API</a><a href='https://evil.other.com/x'>Out</a></main></body></html>",
            "https://docs.example.com/api": "<html><body><main><h1>API Reference</h1><p>Rate limit: 120 req/min.</p></main></body></html>",
        }
        results = web.crawl_site(
            start_url="https://docs.example.com/",
            max_pages=5,
            fetcher=lambda u: pages[u],
        )
        self.assertEqual(len(results), 2)
        titles = {r.title for r in results}
        self.assertTrue(any("docs.example.com" in r.metadata["url"] for r in results))
        self.assertFalse(any("evil.other.com" in r.metadata["url"] for r in results))

        with self.assertRaises(SecurityViolationError):
            web.crawl_site("http://127.0.0.1:8080/", max_pages=2)

    def test_frontend_interactive_pipeline_and_conflict_triage_and_desktop_docs(self) -> None:
        root = Path(__file__).resolve().parent.parent
        js = (root / "apps/web/app.js").read_text(encoding="utf-8")
        self.assertIn("btnRunPipelineDag", js)
        self.assertIn("reviewedConflicts", js)
        self.assertIn("highlightEvidenceText", js)
        self.assertTrue((root / "docs/desktop-install.md").exists())


if __name__ == "__main__":
    unittest.main()
