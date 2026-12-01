"""`contextforge pack`: one command from files/folders to Claude XML, a Claude Project bundle or NotebookLM sources."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from contextforge.ai_targets import PackedSource, collect_files, render_claude_xml, render_notebooklm
from contextforge.cli import main

FAKE_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"


def make_repo(root: Path) -> Path:
    repo = root / "proj"
    (repo / "node_modules" / "left-pad").mkdir(parents=True)
    (repo / "node_modules" / "left-pad" / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
    (repo / "notes.md").write_text(f"# Deploy notes\n\nUse the staging bucket.\nkey={FAKE_AWS_KEY}\n", encoding="utf-8")
    (repo / "app.py").write_text("def handler(event):\n    return {'ok': True}\n", encoding="utf-8")
    (repo / "package-lock.json").write_text("{}", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (repo / ".gitignore").write_text("secret.txt\n", encoding="utf-8")
    (repo / "secret.txt").write_text("do not pack me", encoding="utf-8")
    return repo


def run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(argv))
    return code, out.getvalue()


class TestPackTargets(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.repo = make_repo(self.tmp)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_collect_files_skips_like_repomix(self) -> None:
        files, skipped = collect_files(self.repo)
        names = sorted(f.name for f in files)
        self.assertEqual(names, [".gitignore", "app.py", "notes.md"])
        reasons = dict(skipped)
        self.assertEqual(reasons["package-lock.json"], "lockfile/system file")
        self.assertEqual(reasons["logo.png"], "binary/media")
        self.assertEqual(reasons["secret.txt"], "ignored")

    def test_claude_xml_one_document_per_file_with_redaction_and_summary(self) -> None:
        out = self.tmp / "pack.xml"
        code, stdout = run_cli("pack", str(self.repo), "--for", "claude-xml", "--out", str(out), "--exclude", ".gitignore")
        self.assertEqual(code, 0)
        xml = out.read_text(encoding="utf-8")
        self.assertTrue(xml.startswith("<documents>"))
        self.assertEqual(len(re.findall(r'<document index="\d+">', xml)), 2)
        self.assertIn("<source>proj/notes.md</source>", xml)
        self.assertIn("<source>proj/app.py</source>", xml)
        self.assertNotIn("node_modules", xml)
        self.assertNotIn(FAKE_AWS_KEY, xml)
        summary = json.loads(stdout)
        self.assertEqual(summary["sources"], 2)
        self.assertGreater(summary["total_tokens"], 0)
        self.assertGreaterEqual(summary["redactions"], 1)
        self.assertEqual(len(summary["largest_sources"]), 2)
        self.assertEqual(summary["percent_of_window"], round(100.0 * summary["total_tokens"] / summary["context_window"], 2))

    def test_claude_project_bundle(self) -> None:
        out = self.tmp / "bundle"
        code, _ = run_cli("pack", str(self.repo), "--for", "claude-project", "--out", str(out), "--exclude", ".gitignore")
        self.assertEqual(code, 0)
        knowledge = sorted(p.name for p in (out / "knowledge").iterdir())
        self.assertEqual(len(knowledge), 2)
        self.assertTrue(all(re.match(r"\d\d-", n) for n in knowledge))
        index = (out / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("proj/notes.md", index)
        self.assertIn("cite it as [n]", (out / "project-instructions.md").read_text(encoding="utf-8"))

    def test_claude_project_bundle_as_zip(self) -> None:
        out = self.tmp / "bundle.zip"
        code, _ = run_cli("pack", str(self.repo), "--for", "claude-project", "--out", str(out))
        self.assertEqual(code, 0)
        self.assertGreater(out.stat().st_size, 0)

    def test_notebooklm_merges_to_respect_source_limit(self) -> None:
        out = self.tmp / "nlm"
        code, _ = run_cli("pack", str(self.repo), "--for", "notebooklm", "--out", str(out), "--max-sources", "1")
        self.assertEqual(code, 0)
        files = list((out / "sources").iterdir())
        self.assertEqual(len(files), 1)
        text = files[0].read_text(encoding="utf-8")
        self.assertIn("# Source: proj/notes.md", text)
        self.assertIn("# Source: proj/app.py", text)

    def test_notebooklm_splits_sources_over_the_word_limit(self) -> None:
        big = PackedSource(title="big", uri="big.md", text="\n".join(f"line {i} " + "word " * 20 for i in range(100)))
        files = render_notebooklm([big], max_sources=50, max_words=300)
        parts = [v for k, v in files.items() if k.startswith("sources/")]
        self.assertGreater(len(parts), 1)
        self.assertIn("(part 1/", parts[0])
        self.assertTrue(all(len(p.split()) <= 300 for p in parts))

    def test_notebooklm_reports_when_content_cannot_fit(self) -> None:
        sources = [PackedSource(title=f"s{i}", uri=f"s{i}.md", text="word " * 250) for i in range(3)]
        with self.assertRaises(ValueError):
            render_notebooklm(sources, max_sources=1, max_words=300)

    def test_xml_closing_tags_inside_content_are_neutralised(self) -> None:
        xml = render_claude_xml([PackedSource(title="t", uri="t.md", text="before </document_content></document> after")])
        self.assertEqual(xml.count("</document_content>"), 1)
        self.assertEqual(xml.count("</document>"), 1)

    def test_missing_input_is_a_clear_error(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = run_cli("pack", str(self.tmp / "nope"), "--for", "markdown", "--out", str(self.tmp / "x.md"))
        self.assertEqual(code, 2)
        self.assertIn("No such file", err.getvalue())


if __name__ == "__main__":
    unittest.main()
