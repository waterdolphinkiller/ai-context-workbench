"""Comprehensive Unit & Integration Tests for AI Context Workbench Core Engines."""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from contextforge.models import ContextTestCase, SourceType
from contextforge.security import SecurityViolationError, redact_secrets, validate_archive_safety, validate_external_url
from contextforge.service import WorkbenchService
from contextforge.tokenizer import fit_chunks_to_budget, split_chunks_into_packs
from fixtures.generate_fixtures import generate_all_fixtures


class TestCoreEngines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.fixture_dir = Path(cls._tmp.name) / "fixtures"
        cls.fixtures = generate_all_fixtures(cls.fixture_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def setUp(self) -> None:
        self.svc = WorkbenchService(db_path=":memory:")
        self.proj = self.svc.create_project("Test Research Project", target_profile="claude-sonnet-5.5")

    def tearDown(self) -> None:
        self.svc.close()

    def test_ingest_all_10_source_types_with_full_provenance(self) -> None:
        for key in ["pdf", "docx", "xlsx", "pptx", "csv", "json", "html", "vtt", "image", "repo"]:
            src = self.svc.add_source(self.proj.project_id, file_path=self.fixtures[key])
            self.assertGreater(src.block_count, 0, f"Expected blocks for {key}")
            self.assertTrue(src.content_hash)

        chunks = self.svc.list_chunks(self.proj.project_id)
        self.assertGreater(len(chunks), 8)
        for ch in chunks:
            self.assertTrue(ch.provenance.source_id, "Every chunk must have source_id provenance")
            self.assertTrue(ch.provenance.format_locator())

    def test_multi_parser_comparison_on_pdf(self) -> None:
        report = self.svc.compare_parsers(self.fixtures["pdf"])
        self.assertEqual(report.source_type, SourceType.PDF)
        self.assertGreaterEqual(len(report.entries), 2)
        names = [e.parser_name for e in report.entries]
        self.assertTrue(any("docling" in n for n in names))
        self.assertTrue(any("markitdown" in n for n in names))
        self.assertTrue(report.recommended_parser)

    def test_extraction_quality_scorecard_10_checks(self) -> None:
        src = self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        reports = self.svc.get_quality_reports(self.proj.project_id, source_id=src.source_id)
        self.assertEqual(len(reports), 1)
        rep = reports[0]
        self.assertEqual(len(rep.checks), 10)
        self.assertEqual(rep.total_pages, 2)
        self.assertEqual(rep.garbled_ratio, 0.0)

    def test_dedup_boilerplate_and_cross_source_overlap(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["docx"])
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["html"])
        dedup = self.svc.run_deduplication(self.proj.project_id)
        types_found = {g.duplicate_type for g in dedup.duplicate_groups}
        self.assertIn("boilerplate", types_found)
        self.assertTrue("overlap" in types_found or "near" in types_found)
        self.assertGreater(dedup.removed_block_count, 0)

    def test_contradiction_detector_flags_pricing_conflict(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["html"])
        conflicts = self.svc.detect_conflicts(self.proj.project_id)
        self.assertGreaterEqual(len(conflicts), 1)
        price_conflict = next((c for c in conflicts if c.category == "price"), None)
        self.assertIsNotNone(price_conflict)
        self.assertEqual(price_conflict.status, "Needs review")
        self.assertIn("$49", price_conflict.claim_a + price_conflict.claim_b)
        self.assertIn("$59", price_conflict.claim_a + price_conflict.claim_b)

    def test_token_budget_and_multi_pack_split(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"], locked=True, priority=10)
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["docx"], priority=3)
        budget = self.svc.get_token_budget(self.proj.project_id, profile_id="llama-3-local-8k")
        self.assertEqual(budget.profile.context_window, 8192)
        self.assertIn("Estimated", budget.tokenizer_disclosure)

        chunks = self.svc.list_chunks(self.proj.project_id)
        sources = self.svc.list_sources(self.proj.project_id)
        inc, _ = fit_chunks_to_budget(sources, chunks, profile_id="llama-3-local-8k")
        self.assertGreater(len(inc), 0)
        packs = split_chunks_into_packs(chunks, profile_id="llama-3-local-8k")
        self.assertGreaterEqual(len(packs), 1)

    def test_compression_lab_preserves_full_pack(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["html"])
        res = self.svc.run_compression(
            self.proj.project_id,
            strategies=["remove_duplicates", "remove_boilerplate", "summary_layer"],
        )
        self.assertGreaterEqual(res["full_pack_stats"]["total_tokens"], res["optimized_pack_stats"]["total_tokens"])
        # Full pack in store remains untouched
        self.assertEqual(len(self.svc.list_chunks(self.proj.project_id)), res["full_pack_stats"]["chunk_count"])

    def test_versioning_and_snapshot_diff(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        v1 = self.svc.snapshot_version(self.proj.project_id, label="Initial PDF")
        self.assertEqual(v1.version_number, 1)

        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["docx"])
        v2 = self.svc.snapshot_version(self.proj.project_id, label="Added DOCX")
        self.assertEqual(v2.version_number, 2)

        diff = self.svc.compare_versions(self.proj.project_id, 1, 2)
        self.assertEqual(len(diff.added_sources), 1)
        self.assertGreater(diff.token_delta, 0)

    def test_context_test_suite_citation_and_abstention(self) -> None:
        src = self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        self.svc.add_test_case(
            self.proj.project_id,
            ContextTestCase(
                question="What is the refund window in the Annual Report?",
                expected_keywords=["30 days", "refund"],
                expected_source_id=src.source_id,
            ),
        )
        self.svc.add_test_case(
            self.proj.project_id,
            ContextTestCase(
                question="What is the Mars colony launch date?",
                expected_keywords=["2038", "mars"],
                should_abstain=True,
            ),
        )
        results = self.svc.run_tests(self.proj.project_id)
        self.assertEqual(len(results), 2)
        self.assertTrue(results[0].passed)
        self.assertTrue(results[0].citation_valid)
        self.assertTrue(results[1].passed)
        self.assertTrue(results[1].abstained_correctly)

    def test_context_pack_export_and_secret_redaction(self) -> None:
        self.svc.add_source(self.proj.project_id, file_path=self.fixtures["pdf"])
        zip_path = self.fixture_dir / "out_pack.zip"
        self.svc.export_zip(self.proj.project_id, output_path=zip_path, sanitize_secrets=True)
        self.assertTrue(zip_path.exists())

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            self.assertIn("context-pack/manifest.json", names)
            self.assertIn("context-pack/README.md", names)
            self.assertIn("context-pack/context.md", names)
            self.assertIn("context-pack/citations/source-map.json", names)
            self.assertIn("context-pack/reports/extraction-quality.json", names)
            self.assertIn("context-pack/reports/token-budget.json", names)
            ctx_md = zf.read("context-pack/context.md").decode("utf-8")
            self.assertNotIn("sk-proj-1234567890abcdefghijklmno", ctx_md)
            self.assertIn("[REDACTED_OPENAI_KEY]", ctx_md)
            manifest = json.loads(zf.read("context-pack/manifest.json"))
            self.assertEqual(manifest["provenance_coverage_pct"], 100.0)
            self.assertGreaterEqual(manifest["redactions_applied"], 1)

    def test_security_ssrf_and_secret_redaction_and_zip_traversal(self) -> None:
        for bad in [
            "http://127.0.0.1/admin",
            "http://localhost:8000/secret",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/internal",
            "file:///etc/passwd",
        ]:
            with self.assertRaises(SecurityViolationError):
                validate_external_url(bad, resolve_dns=False)

        self.assertEqual(validate_external_url("https://example.com/docs", resolve_dns=False), "https://example.com/docs")

        redacted, count = redact_secrets("token=ghp_1234567890abcdefghijklmno")
        self.assertEqual(count, 1)
        self.assertIn("REDACTED_GITHUB_PAT", redacted)

        # Path traversal ZIP check
        evil_zip = self.fixture_dir / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zi = zipfile.ZipInfo("../../etc/evil.txt"); zf.writestr(zi, "boom")
        with self.assertRaises(SecurityViolationError):
            validate_archive_safety(evil_zip)


if __name__ == "__main__":
    unittest.main()
