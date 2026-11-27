"""AI-Native API Ergonomics & Agent Fault-Tolerance Tests."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from apps.server.main import create_app


class TestAiNativeApi(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(db_path=":memory:")
        self.client = TestClient(self.app)
        p = self.client.post("/api/projects", json={"name": "AI Agent Research"}).json()
        self.pid = p["project_id"]
        self.client.post(
            f"/api/projects/{self.pid}/sources/text",
            json={
                "title": "pricing_doc_a.md",
                "source_type": "markdown",
                "raw_text": "# Pricing Policy\n\nPro plan price: $49/month. Refund window: 30 days.\n\nDemo key: sk-proj-1234567890abcdefghijklmno",
            },
        )
        self.client.post(
            f"/api/projects/{self.pid}/sources/text",
            json={
                "title": "pricing_web_b.md",
                "source_type": "markdown",
                "raw_text": "# Live Pricing\n\nPro plan price: $59/month starting Q4 2026.",
            },
        )

    def test_self_healing_error_hints_on_missing_project_and_bad_format(self) -> None:
        r404 = self.client.get("/api/projects/prj-doesnotexist")
        self.assertEqual(r404.status_code, 404)
        detail = r404.json()["detail"]
        self.assertEqual(detail["error_code"], "PROJECT_NOT_FOUND")
        self.assertIn("hint", detail)
        self.assertIn(self.pid, detail["valid_options"])
        self.assertEqual(detail["suggested_next_call"]["path"], "/api/projects")

        r400 = self.client.get(f"/api/projects/{self.pid}/export?fmt=invalid_xyz")
        self.assertEqual(r400.status_code, 400)
        d400 = r400.json()["detail"]
        self.assertEqual(d400["error_code"], "INVALID_EXPORT_FORMAT")
        self.assertIn("zip", d400["valid_options"])

    def test_fuzzy_profile_and_format_and_variant_aliases(self) -> None:
        # Agent passes fuzzy "claude" instead of "claude-sonnet-4"
        b = self.client.get(f"/api/projects/{self.pid}/budget?profile_id=claude")
        self.assertEqual(b.status_code, 200)
        self.assertEqual(b.json()["profile"]["profile_id"], "claude-sonnet-5.5")

        # Agent passes fmt=markdown & variant=compact instead of md & optimized
        exp = self.client.get(f"/api/projects/{self.pid}/export?fmt=markdown&variant=compact")
        self.assertEqual(exp.status_code, 200)
        self.assertIn("Source Index", exp.text)

    def test_one_shot_ai_context_query_xml_and_markdown_and_auto_project(self) -> None:
        # Agent omits project_id (auto-resolves single project) and uses fuzzy profile="gpt4"
        res = self.client.post(
            "/api/ai/context-query",
            json={
                "query": "Pro plan price refund",
                "max_tokens": 2000,
                "profile_id": "gpt4",
                "output_format": "xml",
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["resolved_inputs"]["project_id"], self.pid)
        self.assertEqual(body["resolved_inputs"]["profile_id"], "gpt-6.2")
        self.assertIn("<context_pack", body["prompt_context"])
        self.assertIn("<conflicts_requiring_review>", body["prompt_context"])
        self.assertNotIn("sk-proj-1234567890abcdefghijklmno", body["prompt_context"])
        self.assertGreaterEqual(len(body["citations"]), 1)

        # Markdown output format
        res_md = self.client.post(
            "/api/ai/context-query",
            json={"project_id": "AI Agent Research", "query": "refund", "output_format": "markdown"},
        )
        self.assertEqual(res_md.status_code, 200)
        self.assertIn("# Context Query: refund", res_md.json()["prompt_context"])

    def test_bounded_pagination_and_compact_chunks(self) -> None:
        r = self.client.get(f"/api/projects/{self.pid}/chunks?limit=1&offset=0&compact=true&max_chars=40")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(int(r.headers["x-returned-count"]), 1)
        self.assertGreaterEqual(int(r.headers["x-total-count"]), 2)
        items = r.json()
        self.assertEqual(len(items), 1)
        self.assertIn("locator", items[0])
        self.assertNotIn("block_ids", items[0])
        self.assertLessEqual(len(items[0]["text"]), 45)

    def test_llms_txt_and_ai_manifest_routes(self) -> None:
        r_llms = self.client.get("/llms.txt")
        self.assertEqual(r_llms.status_code, 200)
        self.assertIn("AI Context Workbench", r_llms.text)

        r_man = self.client.get("/api/ai/manifest")
        self.assertEqual(r_man.status_code, 200)
        man = r_man.json()
        self.assertEqual(man["one_shot_endpoint"], "/api/ai/context-query")
        self.assertIn("claude", man["profile_aliases"])


if __name__ == "__main__":
    unittest.main()
