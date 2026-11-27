"""v3.5.0 GEO, US SEO, Editorial Storytelling & Detailed FAQ Verification Tests."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app


class TestV35GeoSeoEditorial(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent.parent
        self.client = TestClient(create_app(db_path=":memory:"))

    def test_homepage_contains_story_guide_faq_and_dual_jsonld(self) -> None:
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("why we built contextforge", r.text.lower())
        self.assertIn("Frequently Asked Questions", r.text)
        scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', r.text, re.DOTALL)
        self.assertGreaterEqual(len(scripts), 2, "Homepage should include SoftwareApplication and FAQPage JSON-LD")
        types = {json.loads(s)["@type"] for s in scripts}
        self.assertIn("SoftwareApplication", types)
        self.assertIn("FAQPage", types)

    def test_guide_llms_full_and_ai_crawler_robots_served(self) -> None:
        r_guide = self.client.get("/guide")
        self.assertEqual(r_guide.status_code, 200)
        self.assertIn("The Last Mile Before Your Prompt.", r_guide.text)
        self.assertIn('"@type": "HowTo"', r_guide.text)

        r_full = self.client.get("/llms-full.txt")
        self.assertEqual(r_full.status_code, 200)
        self.assertIn("Verified Engineering Benchmarks", r_full.text)

        r_robots = self.client.get("/robots.txt")
        self.assertEqual(r_robots.status_code, 200)
        for bot in ("GPTBot", "ClaudeBot", "PerplexityBot", "OAI-SearchBot"):
            self.assertIn(bot, r_robots.text)

    def test_zero_cjk_in_all_us_facing_geo_seo_files(self) -> None:
        cjk = re.compile(r"[\u4e00-\u9fff]")
        for p in [
            self.root / "apps/web/index.html",
            self.root / "apps/web/guide.html",
            self.root / "llms.txt",
            self.root / "llms-full.txt",
            self.root / "apps/web/robots.txt",
        ]:
            self.assertIsNone(cjk.search(p.read_text(encoding="utf-8")), f"Unexpected CJK found in {p}")


if __name__ == "__main__":
    unittest.main()
