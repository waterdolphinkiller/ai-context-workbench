"""v2.0 Engine Verification Tests: O(N) SimHash-LSH Dedup, Incremental Storage, Streaming CSV, .gitignore, Job Cancellation, Plugin Registry & Pipeline DAG."""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from apps.server.main import create_app
from contextforge.chunking import _split_oversized_text, build_structural_chunks
from contextforge.dedup import deduplicate_sources
from contextforge.jobs import JobManager
from contextforge.models import BlockType, ContentBlock, Provenance, SourceRecord, SourceType
from contextforge.pipeline import PipelineContext
from contextforge.registry import default_registry
from contextforge.service import WorkbenchService
from contextforge.tokenizer import estimate_tokens


class TestV2Engine(unittest.TestCase):
    def test_cjk_chunk_budget(self) -> None:
        numbered = "\n\n".join(f"{i:04d}中文行" for i in range(120))
        for text, budget, profile in (
            ("中文" * 2000, 800, "claude-sonnet-5.5"),
            ("prefix " + "a" * 12000, 800, "llama-3-local-8k"),
            (numbered, 48, "claude-sonnet-5.5"),
            ("甲乙丙丁\n戊己庚辛", 2, "custom-100k"),
        ):
            with self.subTest(budget=budget, profile=profile):
                block = ContentBlock(text=text, provenance=Provenance(source_id="demo", page=4))
                src = SourceRecord(source_id="demo", project_id="p", source_type="markdown", title="test", blocks=[block])
                chunks = build_structural_chunks(
                    [src], max_chunk_tokens=budget, profile_id=profile, merged_citations={block.block_id: ["copy"]}
                )
                self.assertTrue(chunks)
                for chunk in chunks:
                    self.assertLessEqual(chunk.token_count, budget)
                    self.assertGreater(chunk.token_count, 0)
                    self.assertEqual(chunk.token_count, estimate_tokens(chunk.text, profile))
                    self.assertEqual((chunk.provenance.source_id, chunk.provenance.page), ("demo", 4))
                    self.assertEqual(chunk.dedup_sources, ["copy"])
                self.assertEqual("".join(_split_oversized_text(text, budget, profile, overlap_tokens=0)), text)
                if text == numbered:
                    restored = chunks[0].text
                    for chunk in chunks[1:]:
                        overlap = max(i for i in range(len(chunk.text)) if restored.endswith(chunk.text[:i]))
                        restored += chunk.text[overlap:]
                    self.assertEqual(restored, text)

    def test_split_chunks_use_their_own_heading_path(self) -> None:
        blocks = [
            ContentBlock(text="small", provenance=Provenance(source_id="demo", heading_path=["Section1"])),
            ContentBlock(block_id="b2", text="a" * 600,
                         provenance=Provenance(source_id="demo", heading_path=["Section2"])),
            ContentBlock(text="Section3", type=BlockType.HEADING, provenance=Provenance(source_id="demo")),
            ContentBlock(text="b" * 600, provenance=Provenance(source_id="demo")),
        ]
        src = SourceRecord(source_id="demo", project_id="p", source_type="markdown", title="test", blocks=blocks)
        chunks = build_structural_chunks([src], max_chunk_tokens=80)
        self.assertEqual(chunks[0].heading_path, ["Section1"])
        parts = [chunk for chunk in chunks if chunk.block_ids[0].startswith("b2-p")]
        self.assertGreater(len(parts), 1)
        for chunk in parts:
            self.assertEqual(chunk.heading_path, ["Section2"])
            self.assertEqual(chunk.provenance.heading_path, ["Section2"])
        self.assertEqual(chunks[-1].heading_path, ["Section3"])

    def test_chunk_budget_includes_separators_and_keeps_tables_atomic(self) -> None:
        prov = Provenance(source_id="demo")
        blocks = [ContentBlock(text="abc", provenance=prov) for _ in range(2)]
        blocks.append(ContentBlock(text="1234567", type=BlockType.HEADING, provenance=prov))
        blocks.append(ContentBlock(text="表格" * 20, type=BlockType.TABLE, provenance=prov))
        src = SourceRecord(source_id="demo", project_id="p", source_type="markdown", title="test", blocks=blocks)
        chunks = build_structural_chunks([src], max_chunk_tokens=2)
        self.assertTrue(all(chunk.token_count <= 2 for chunk in chunks[:-1]))
        self.assertEqual(chunks[-1].text, blocks[-1].text)

    def test_simhash_lsh_near_dedup_accuracy_and_linear_scaling(self) -> None:
        # Verify near-duplicates ARE still caught accurately
        b1 = ContentBlock(
            type=BlockType.PARAGRAPH,
            text="ContextForge prepares clean, traceable, model-ready context packs locally with full source provenance and token budgets.",
            provenance=Provenance(source_id="s1", original_uri="doc1"),
        )
        b2 = ContentBlock(
            type=BlockType.PARAGRAPH,
            text="ContextForge prepares clean, traceable, model-ready context packs locally with full source provenance and token budget.",
            provenance=Provenance(source_id="s2", original_uri="doc2"),
        )
        s1 = SourceRecord(project_id="p", source_type=SourceType.TEXT, title="d1", blocks=[b1])
        s2 = SourceRecord(project_id="p", source_type=SourceType.TEXT, title="d2", blocks=[b2])
        kept, rep, _ = deduplicate_sources([s1, s2], similarity_threshold=0.80)
        self.assertEqual(len(kept), 1)
        self.assertEqual(rep.removed_block_count, 1)

        # 3,000 unique blocks took 3,924ms with the O(N^2) v1.0 dedup; LSH runs in a few hundred ms.
        # The 2,000ms ceiling still catches a return to quadratic scaling without failing on slow
        # or busy CI runners (500ms failed at 622-1020ms on ordinary machines).
        blocks = [
            ContentBlock(
                type=BlockType.PARAGRAPH,
                text=f"Paragraph {i}: Unique engineering benchmark sentence number {i} testing O(N) LSH SimHash scaling across enterprise documents.",
                provenance=Provenance(source_id="s1", original_uri="mem"),
            )
            for i in range(3000)
        ]
        big = SourceRecord(project_id="p", source_type=SourceType.TEXT, title="big", blocks=blocks)
        t0 = time.perf_counter()
        _, rep_big, _ = deduplicate_sources([big])
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(rep_big.total_blocks_scanned, 3000)
        self.assertLess(dt_ms, 2000.0, f"Expected O(N) LSH dedup < 2000ms, got {dt_ms:.1f}ms")

    def test_streaming_csv_and_gitignore_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            csv_p = root / "stream_test.csv"
            with csv_p.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["id", "val"])
                for i in range(2000):
                    w.writerow([i, f"v{i}"])

            repo = root / "myrepo"
            repo.mkdir()
            (repo / ".gitignore").write_text("ignored_secret.py\n*.tmp\n", encoding="utf-8")
            (repo / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (repo / "ignored_secret.py").write_text("SECRET = '123'\n", encoding="utf-8")

            svc = WorkbenchService(db_path=root / "wal.db")
            p = svc.create_project("v2 Stream Test")
            s_csv = svc.add_source(p.project_id, file_path=csv_p)
            self.assertEqual(s_csv.metadata["row_count"], 2000)
            self.assertIn("streamed", s_csv.blocks[0].text)

            s_repo = svc.add_source(p.project_id, file_path=repo)
            self.assertEqual(s_repo.metadata["files_indexed"], 1)
            all_txt = "\n".join(b.text for b in s_repo.blocks)
            self.assertIn("app.py", all_txt)
            self.assertNotIn("ignored_secret.py", all_txt)
            svc.close()

    def test_cancellable_job_manager_under_1s(self) -> None:
        jm = JobManager(max_workers=2)

        def long_task(token, progress):
            for i in range(100):
                token.raise_if_cancelled()
                progress(i, f"step {i}")
                time.sleep(0.01)
            return "done"

        job = jm.submit("crawl", long_task)
        time.sleep(0.03)
        jm.cancel(job.job_id)
        for _ in range(50):
            cur = jm.get(job.job_id)
            if cur and cur.status == "cancelled":
                break
            time.sleep(0.01)
        cur = jm.get(job.job_id)
        self.assertIsNotNone(cur)
        self.assertEqual(cur.status, "cancelled")
        self.assertIsNotNone(cur.cancel_latency_ms)
        self.assertLess(cur.cancel_latency_ms, 1000.0)
        jm.shutdown(wait=False)

    def test_pipeline_dag_and_custom_plugin_stage_and_api(self) -> None:
        # Register custom plugin stage dynamically
        def custom_tag_stage(ctx: PipelineContext, params: dict) -> PipelineContext:
            ctx.stage_logs.append({"stage": "custom_tag", "tag": params.get("tag", "v2")})
            return ctx

        default_registry.register_stage("custom_tag", custom_tag_stage)

        app = create_app(db_path=":memory:")
        client = TestClient(app)

        plugins = client.get("/api/plugins").json()
        self.assertIn("custom_tag", plugins["stages"])
        self.assertIn("docling", plugins["parsers"])

        proj = client.post("/api/projects", json={"name": "DAG Test"}).json()
        pid = proj["project_id"]
        client.post(
            f"/api/projects/{pid}/sources/text",
            json={
                "title": "doc.md",
                "source_type": "markdown",
                "raw_text": "# API\nPro plan price: $49.\nSecret: sk-proj-1234567890abcdefghijklmno\n\nAll rights reserved © 2026.",
            },
        )
        res = client.post(
            f"/api/projects/{pid}/pipeline/run",
            json={
                "profile_id": "claude-sonnet-5.5",
                "stages": [
                    {"stage": "deduplicate", "params": {"remove_boilerplate": True}},
                    {"stage": "structural_chunk"},
                    {"stage": "redact_secrets"},
                    {"stage": "custom_tag", "params": {"tag": "verified"}},
                ],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["redactions_applied"], 1)
        self.assertEqual(len(body["stage_logs"]), 4)

    def test_builtin_exporters_registered_and_async_upload_job(self) -> None:
        app = create_app(db_path=":memory:")
        client = TestClient(app)

        plugins = client.get("/api/plugins").json()
        for exp_name in ("zip", "folder", "md", "jsonl", "csv"):
            self.assertIn(exp_name, plugins["exporters"])

        proj = client.post("/api/projects", json={"name": "Async Upload Test"}).json()
        pid = proj["project_id"]
        resp = client.post(
            f"/api/projects/{pid}/sources/upload/async",
            files={"file": ("async_note.md", b"# Async Note\n\nStreamed via background JobManager.", "text/markdown")},
        )
        self.assertEqual(resp.status_code, 200)
        job_id = resp.json()["job_id"]

        final_job = None
        for _ in range(50):
            final_job = client.get(f"/api/jobs/{job_id}").json()
            if final_job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.01)
        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["status"], "completed")
        self.assertEqual(final_job["result"]["title"], "async_note")


if __name__ == "__main__":
    unittest.main()
