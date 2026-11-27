"""Verification Tests for Web Studio, 10 SEO Tool Pages, Schema.org JSON-LD, and GEO/SEO Files."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app


class TestWebAndSeo(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent.parent
        self.client = TestClient(create_app(db_path=":memory:"))

    def test_main_studio_and_static_assets_served(self) -> None:
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Prepare better context for every AI.", r.text)
        self.assertIn("application/ld+json", r.text)
        self.assertEqual(self.client.get("/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/app.js").status_code, 200)
        self.assertEqual(self.client.get("/sitemap.xml").status_code, 200)
        self.assertEqual(self.client.get("/robots.txt").status_code, 200)
        self.assertTrue((self.root / "llms.txt").exists())

    def test_all_10_seo_tool_pages_valid_html_and_jsonld(self) -> None:
        slugs = [
            "pdf-to-markdown",
            "pdf-to-text",
            "url-to-markdown",
            "website-to-markdown",
            "youtube-transcript-generator",
            "llm-token-counter",
            "json-formatter",
            "text-chunker",
            "docx-to-markdown",
            "markdown-to-pdf",
        ]
        for slug in slugs:
            r = self.client.get(f"/{slug}")
            self.assertEqual(r.status_code, 200, f"Route /{slug} failed")
            m = re.search(r'<script type="application/ld\+json">(.*?)</script>', r.text, re.DOTALL)
            self.assertIsNotNone(m, f"Missing JSON-LD on /{slug}")
            ld = json.loads(m.group(1))
            self.assertEqual(ld["@context"], "https://schema.org")
            self.assertIn("Frequently Asked Questions", r.text)


if __name__ == "__main__":
    unittest.main()
