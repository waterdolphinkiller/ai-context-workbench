"""End-to-End Tests for FastAPI REST API, CLI, and 9-Tool JSON-RPC MCP Server."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app
from contextforge.cli import main as cli_main
from contextforge.mcp_server import ContextForgeMCPServer
from contextforge.service import WorkbenchService
from fixtures.generate_fixtures import generate_all_fixtures


class TestApiCliMcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls._tmp.name)
        cls.fixtures = generate_all_fixtures(cls.base / "fixtures")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_fastapi_full_workflow(self) -> None:
        app = create_app(db_path=":memory:")
        client = TestClient(app)

        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertGreaterEqual(len(client.get("/api/profiles").json()), 5)

        # Create project
        p = client.post("/api/projects", json={"name": "API Test Pack"}).json()
        pid = p["project_id"]

        # Upload PDF + HTML
        with self.fixtures["pdf"].open("rb") as f:
            r = client.post(f"/api/projects/{pid}/sources/upload", files={"file": ("annual_report_2026.pdf", f, "application/pdf")})
            self.assertEqual(r.status_code, 200)
        with self.fixtures["html"].open("rb") as f:
            r = client.post(f"/api/projects/{pid}/sources/upload", files={"file": ("pricing_live.html", f, "text/html")})
            self.assertEqual(r.status_code, 200)

        # SSRF blocked on /sources/url
        bad_url = client.post(f"/api/projects/{pid}/sources/url", json={"url": "http://127.0.0.1:8080/internal"})
        self.assertEqual(bad_url.status_code, 400)

        # Quality, Dedup, Budget, Conflicts, Compression, Snapshot, Export
        self.assertEqual(len(client.get(f"/api/projects/{pid}/quality").json()), 2)
        self.assertGreater(client.get(f"/api/projects/{pid}/dedup").json()["removed_block_count"], 0)
        self.assertGreater(client.get(f"/api/projects/{pid}/budget").json()["current_source_tokens"], 0)
        self.assertGreaterEqual(len(client.get(f"/api/projects/{pid}/conflicts").json()), 1)

        comp = client.post(f"/api/projects/{pid}/compression", json={"strategies": ["remove_duplicates", "remove_boilerplate"]})
        self.assertEqual(comp.status_code, 200)

        v1 = client.post(f"/api/projects/{pid}/versions", json={"label": "v1"}).json()
        self.assertEqual(v1["version_number"], 1)

        exp_zip = client.get(f"/api/projects/{pid}/export?fmt=zip&variant=optimized")
        self.assertEqual(exp_zip.status_code, 200)
        self.assertEqual(exp_zip.headers["content-type"], "application/zip")
        self.assertGreater(len(exp_zip.content), 200)

        exp_md = client.get(f"/api/projects/{pid}/export?fmt=md")
        self.assertEqual(exp_md.status_code, 200)
        self.assertIn("Source Index", exp_md.text)

    def test_cli_end_to_end(self) -> None:
        db = self.base / "cli_test.db"

        def run_cli(*args: str) -> dict:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--db", str(db), *args])
            self.assertEqual(rc, 0)
            return json.loads(buf.getvalue())

        proj = run_cli("init", "CLI Project")
        pid = proj["project_id"]
        run_cli("add", pid, str(self.fixtures["pdf"]))
        run_cli("add", pid, str(self.fixtures["docx"]))

        cmp_rep = run_cli("compare", str(self.fixtures["pdf"]))
        self.assertTrue(cmp_rep["recommended_parser"])

        q = run_cli("quality", pid)
        self.assertEqual(len(q), 2)

        v1 = run_cli("snapshot", pid, "--label", "first")
        self.assertEqual(v1["version_number"], 1)

        out_zip = self.base / "cli_export.zip"
        built = run_cli("build", pid, "--out", str(out_zip), "--format", "zip")
        self.assertEqual(built["status"], "exported")
        self.assertTrue(out_zip.exists())

    def test_mcp_server_all_9_tools_and_allowlist(self) -> None:
        svc = WorkbenchService(db_path=":memory:")
        p1 = svc.create_project("Authorized Project")
        p2 = svc.create_project("Private Project")
        s1 = svc.add_source(p1.project_id, file_path=self.fixtures["pdf"])
        v1 = svc.snapshot_version(p1.project_id, label="v1")
        svc.add_source(p1.project_id, file_path=self.fixtures["docx"])
        v2 = svc.snapshot_version(p1.project_id, label="v2")
        chunks = svc.list_chunks(p1.project_id)

        mcp = ContextForgeMCPServer(svc, allowed_projects=[p1.project_id])

        # Initialize & tools/list
        init_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "ai-context-workbench-mcp")
        tools_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertEqual(len(tool_names), 9)

        def call_tool(name: str, arguments: dict) -> dict:
            resp = mcp.handle_request({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
            self.assertNotIn("error", resp, f"Tool {name} failed: {resp}")
            return json.loads(resp["result"]["content"][0]["text"])

        projs = call_tool("list_projects", {})
        self.assertEqual([p["project_id"] for p in projs], [p1.project_id])

        self.assertEqual(len(call_tool("list_sources", {"project_id": p1.project_id})), 2)
        self.assertGreaterEqual(len(call_tool("search_context", {"project_id": p1.project_id, "query": "refund"})), 1)
        self.assertEqual(call_tool("get_context_chunk", {"chunk_id": chunks[0].chunk_id})["chunk_id"], chunks[0].chunk_id)
        self.assertEqual(call_tool("get_source_metadata", {"source_id": s1.source_id})["source_id"], s1.source_id)
        self.assertTrue(call_tool("get_source_location", {"chunk_id": chunks[0].chunk_id})["formatted_locator"])
        self.assertIn("manifest.json", call_tool("build_context_pack", {"project_id": p1.project_id})["files"])
        self.assertEqual(
            call_tool("compare_context_versions", {"project_id": p1.project_id, "from_version": v1.version_number, "to_version": v2.version_number})["to_version"],
            2,
        )
        self.assertEqual(len(call_tool("get_extraction_report", {"project_id": p1.project_id})), 2)

        # Unauthorized project blocked
        denied = mcp.handle_request(
            {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "list_sources", "arguments": {"project_id": p2.project_id}}}
        )
        self.assertIn("error", denied)
        svc.close()


if __name__ == "__main__":
    unittest.main()
