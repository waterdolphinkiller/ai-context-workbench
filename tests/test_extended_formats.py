"""v2.4.0 Extended Formats & Safe Batch ZIP Ingestion Tests."""

from __future__ import annotations

import json
import mailbox
import tempfile
import unittest
import zipfile
from email.message import EmailMessage
from pathlib import Path

from contextforge.security import SecurityViolationError
from contextforge.service import WorkbenchService


class TestExtendedFormats(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.svc = WorkbenchService(db_path=self.root / "ext.db")
        self.proj = self.svc.create_project("Extended Formats Project")

    def tearDown(self) -> None:
        self.svc.close()
        self._tmp.cleanup()

    def test_eml_and_mbox_email_archives(self) -> None:
        eml_p = self.root / "client_brief.eml"
        msg = EmailMessage()
        msg["Subject"] = "Q4 Renewal Terms"
        msg["From"] = "legal@acme.example"
        msg["To"] = "sales@acme.example"
        msg["Date"] = "Fri, 27 Nov 2026 10:00:00 -0500"
        msg.set_content("Pro plan price: $49/month.\n\nRefund window: 30 days.")
        eml_p.write_bytes(msg.as_bytes())

        s_eml = self.svc.add_source(self.proj.project_id, file_path=eml_p)
        self.assertEqual(s_eml.title, "Q4 Renewal Terms")
        self.assertIn("legal@acme.example", "\n".join(b.text for b in s_eml.blocks))

        mbox_p = self.root / "thread.mbox"
        mb = mailbox.mbox(str(mbox_p))
        mb.add(msg)
        mb.flush()
        mb.close()
        s_mb = self.svc.add_source(self.proj.project_id, file_path=mbox_p)
        self.assertEqual(s_mb.metadata["message_count"], 1)

    def test_epub_and_rtf_parsing(self) -> None:
        epub_p = self.root / "handbook.epub"
        with zipfile.ZipFile(epub_p, "w") as zf:
            zf.writestr("OEBPS/ch1.xhtml", "<html><body><h1>Chapter 1: Context</h1><p>Local-first context packs scale cleanly.</p></body></html>")
        s_epub = self.svc.add_source(self.proj.project_id, file_path=epub_p)
        self.assertEqual(s_epub.metadata["chapters"], 1)
        self.assertIn("Local-first context packs", "\n".join(b.text for b in s_epub.blocks))

        rtf_p = self.root / "memo.rtf"
        rtf_p.write_text(r"{\rtf1\ansi {\fonttbl\f0 Arial;} Hello from RTF memo.\par Second paragraph here.}", encoding="utf-8")
        s_rtf = self.svc.add_source(self.proj.project_id, file_path=rtf_p)
        rtf_txt = "\n".join(b.text for b in s_rtf.blocks)
        self.assertIn("Hello from RTF memo.", rtf_txt)
        self.assertNotIn("\\rtf1", rtf_txt)

    def test_tsv_jsonl_xml_yaml(self) -> None:
        tsv_p = self.root / "metrics.tsv"
        tsv_p.write_text("region\trevenue\nUS-East\t1200\nUS-West\t1450\n", encoding="utf-8")
        s_tsv = self.svc.add_source(self.proj.project_id, file_path=tsv_p)
        self.assertEqual(s_tsv.metadata["delimiter"], "\t")
        self.assertEqual(s_tsv.metadata["columns"], ["region", "revenue"])

        jsonl_p = self.root / "events.jsonl"
        jsonl_p.write_text("\n".join(json.dumps({"id": i, "event": "click"}) for i in range(150)) + "\n", encoding="utf-8")
        s_jl = self.svc.add_source(self.proj.project_id, file_path=jsonl_p)
        self.assertEqual(s_jl.metadata["record_count"], 150)

        xml_p = self.root / "catalog.xml"
        xml_p.write_text("<catalog><item><name>ContextForge</name><price>$49</price></item></catalog>", encoding="utf-8")
        s_xml = self.svc.add_source(self.proj.project_id, file_path=xml_p)
        self.assertIn("ContextForge", "\n".join(b.text for b in s_xml.blocks))

        yaml_p = self.root / "deploy.yaml"
        yaml_p.write_text("service: contextforge\nport: 8765\nlocal_first: true\n", encoding="utf-8")
        s_yaml = self.svc.add_source(self.proj.project_id, file_path=yaml_p)
        self.assertIn("YAML Mapping", s_yaml.blocks[0].text)

    def test_safe_batch_zip_ingestion_and_traversal_block(self) -> None:
        good_zip = self.root / "docs_bundle.zip"
        with zipfile.ZipFile(good_zip, "w") as zf:
            zf.writestr("notes.md", "# Release Notes\nAll systems go.")
            zf.writestr("sub/data.tsv", "k\tv\na\t1\n")
            zf.writestr("__MACOSX/._notes.md", "junk")

        ingested = self.svc.add_zip_bundle(self.proj.project_id, good_zip)
        self.assertEqual(len(ingested), 2)

        evil_zip = self.root / "evil_bundle.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zi = zipfile.ZipInfo("../../etc/passwd")
            zf.writestr(zi, "root:x:0:0")
        with self.assertRaises(SecurityViolationError):
            self.svc.add_zip_bundle(self.proj.project_id, evil_zip)


if __name__ == "__main__":
    unittest.main()
