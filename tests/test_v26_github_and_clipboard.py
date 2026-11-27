"""v2.6.0 Tests: Public GitHub Repo URL Ingestion & One-Click Copy Context to Clipboard UI."""

from __future__ import annotations

import io
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app
from contextforge.parsers.github_adapter import parse_github_repo_url
from contextforge.security import SecurityViolationError
from contextforge.service import WorkbenchService


def _make_sample_github_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("demo-repo-main/.gitignore", "ignored_key.py\n")
        zf.writestr("demo-repo-main/README.md", "# Demo Repo\nPublic GitHub repo packed with ContextForge.\n")
        zf.writestr("demo-repo-main/app.py", "def run() -> str:\n    return 'ok'\n")
        zf.writestr("demo-repo-main/ignored_key.py", "SECRET = 'DO_NOT_INCLUDE'\n")
    return buf.getvalue()


class TestV26GithubAndClipboard(unittest.TestCase):
    def test_github_url_validation_and_ssrf_block(self) -> None:
        self.assertEqual(parse_github_repo_url("https://github.com/waterdolphinkiller/ai-context-workbench"), ("waterdolphinkiller", "ai-context-workbench", None))
        self.assertEqual(parse_github_repo_url("https://github.com/org/repo.git"), ("org", "repo", None))
        self.assertEqual(parse_github_repo_url("https://github.com/org/repo/tree/dev"), ("org", "repo", "dev"))

        for bad in ["https://evil.com/org/repo", "http://127.0.0.1/org/repo", "file:///etc/passwd"]:
            with self.assertRaises(SecurityViolationError):
                parse_github_repo_url(bad)

    def test_github_repo_ingestion_via_service_and_gitignore(self) -> None:
        svc = WorkbenchService(db_path=":memory:")
        proj = svc.create_project("GitHub Test")
        src = svc.add_source(
            proj.project_id,
            url="https://github.com/acme/demo-repo",
            options={"raw_zip_bytes": _make_sample_github_zip()},
        )
        self.assertEqual(src.title, "acme/demo-repo")
        self.assertEqual(src.parser_used, "github-repo")
        self.assertEqual(src.metadata["files_indexed"], 2)
        all_txt = "\n".join(b.text for b in src.blocks)
        self.assertIn("def run()", all_txt)
        self.assertNotIn("DO_NOT_INCLUDE", all_txt)
        svc.close()

    def test_github_endpoint_rejects_non_github_host(self) -> None:
        client = TestClient(create_app(db_path=":memory:"))
        pid = client.post("/api/projects", json={"name": "GH API"}).json()["project_id"]
        bad = client.post(f"/api/projects/{pid}/sources/github", json={"url": "http://localhost:8080/a/b"})
        self.assertEqual(bad.status_code, 400)

    def test_frontend_has_copy_clipboard_and_github_repo_ui(self) -> None:
        root = Path(__file__).resolve().parent.parent
        html = (root / "apps/web/index.html").read_text(encoding="utf-8")
        js = (root / "apps/web/app.js").read_text(encoding="utf-8")
        self.assertIn('id="btnCopyContext"', html)
        self.assertIn('id="btnQuickGithub"', html)
        self.assertIn("copyContextToClipboard", js)
        self.assertIn("/sources/github", js)


if __name__ == "__main__":
    unittest.main()
