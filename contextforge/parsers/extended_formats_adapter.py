"""Extended Zero-Heavy-Dependency Format Adapter (v2.4.0).

Natively parses:
- Email archives: .eml, .mbox (Python stdlib email + mailbox, preserves Subject/From/To/Date provenance)
- E-Books: .epub (ZIP-bomb checked + chapter-ordered XHTML extraction)
- Rich Text: .rtf (control-word & header-group stripping)
- Structured Data: .jsonl / .ndjson (O(1)-RAM streaming), .xml, .yaml / .yml
"""

from __future__ import annotations

import email
import json
import mailbox
import re
import zipfile
from datetime import datetime, timezone
from email import policy as email_policy
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from bs4 import BeautifulSoup

from contextforge.encoding_utils import detect_file_encoding, read_text_smart
from contextforge.models import BlockType, ContentBlock, Provenance, SourceType, content_sha256
from contextforge.parsers.base import ParseResult, ParserAdapter
from contextforge.security import validate_archive_safety


def _strip_rtf(raw_rtf: str) -> str:
    """Cleanly extract readable text from RTF documents using stdlib regex parsing."""
    # Remove known metadata/header groups like fonttbl, colortbl, stylesheet, info
    cleaned = re.sub(r"\{\\\*?[a-zA-Z]+(?:\s+[^\{\}]*)?[\{\}]*?(?:fonttbl|colortbl|stylesheet|pict|object)[\s\S]*?\}", "", raw_rtf)
    # Decode hex escapes like \'e9
    def _hex_sub(m: re.Match[str]) -> str:
        try:
            return bytes.fromhex(m.group(1)).decode("cp1252", errors="replace")
        except Exception:
            return ""
    cleaned = re.sub(r"\\'([0-9a-fA-F]{2})", _hex_sub, cleaned)
    # Convert \par and \line to newlines
    cleaned = re.sub(r"\\(?:par|line)\b\s?", "\n", cleaned)
    cleaned = re.sub(r"\\tab\b\s?", "\t", cleaned)
    # Remove remaining RTF control words and braces
    cleaned = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", cleaned)
    cleaned = re.sub(r"[{}]", "", cleaned)
    # Normalize whitespace
    lines = [ln.strip() for ln in cleaned.splitlines()]
    return "\n\n".join(ln for ln in lines if ln)


def _extract_email_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        plain_parts: List[str] = []
        html_parts: List[str] = []
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition", ""))
            if "attachment" in disp.lower():
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                plain_parts.append(decoded.strip())
            elif ctype == "text/html":
                html_parts.append(decoded)
        if plain_parts:
            return "\n\n".join(p for p in plain_parts if p)
        if html_parts:
            soup = BeautifulSoup("\n".join(html_parts), "lxml")
            for tag in soup(["script", "style"]):
                tag.decompose()
            return soup.get_text("\n", strip=True)
        return ""
    payload = msg.get_payload(decode=True)
    if payload is None:
        return str(msg.get_payload() or "").strip()
    charset = msg.get_content_charset() or "utf-8"
    decoded = payload.decode(charset, errors="replace")
    if msg.get_content_type() == "text/html":
        soup = BeautifulSoup(decoded, "lxml")
        for tag in soup(["script", "style"]):
            tag.decompose()
        return soup.get_text("\n", strip=True)
    return decoded.strip()


class ExtendedFormatsAdapter(ParserAdapter):
    """Native structural parser for .eml, .mbox, .epub, .rtf, .jsonl/.ndjson, .xml, and .yaml/.yml."""

    name = "extended-native"
    version = "2.4.0"
    supported_types = {
        SourceType.EMAIL,
        SourceType.EPUB,
        SourceType.RTF,
        SourceType.JSONL,
        SourceType.XML,
        SourceType.YAML,
    }

    def parse(
        self,
        source_id: str,
        file_path: Optional[Path] = None,
        raw_text: Optional[str] = None,
        url: Optional[str] = None,
        source_type: Optional[SourceType] = None,
        original_uri: str = "",
        options: Optional[Dict[str, Any]] = None,
    ) -> ParseResult:
        if file_path is None:
            raise ValueError("ExtendedFormatsAdapter requires a local file_path.")
        validate_archive_safety(file_path)
        updated_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()
        uri = original_uri or str(file_path)
        ext = file_path.suffix.lower()

        if source_type == SourceType.EMAIL or ext in {".eml", ".mbox"}:
            if ext == ".mbox":
                return self._parse_mbox(source_id, file_path, uri, updated_at)
            return self._parse_eml(source_id, file_path, uri, updated_at)
        if source_type == SourceType.EPUB or ext == ".epub":
            return self._parse_epub(source_id, file_path, uri, updated_at)
        if source_type == SourceType.RTF or ext == ".rtf":
            return self._parse_rtf(source_id, file_path, uri, updated_at)
        if source_type == SourceType.JSONL or ext in {".jsonl", ".ndjson"}:
            return self._parse_jsonl(source_id, file_path, uri, updated_at)
        if source_type == SourceType.XML or ext == ".xml":
            return self._parse_xml(source_id, file_path, uri, updated_at)
        if source_type == SourceType.YAML or ext in {".yaml", ".yml"}:
            return self._parse_yaml(source_id, file_path, uri, updated_at)

        raise ValueError(f"Unsupported extended format: {ext}")

    def _parse_eml(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        raw = file_path.read_bytes()
        msg = email.message_from_bytes(raw, policy=email_policy.default)
        subject = str(msg.get("Subject") or file_path.stem).strip()
        sender = str(msg.get("From") or "Unknown").strip()
        recipient = str(msg.get("To") or "Unknown").strip()
        date_str = str(msg.get("Date") or updated_at).strip()
        body = _extract_email_body(msg)

        header_text = f"Subject: {subject}\nFrom: {sender}\nTo: {recipient}\nDate: {date_str}"
        blocks = [
            ContentBlock(
                type=BlockType.HEADING,
                level=1,
                text=subject,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    heading_path=[subject],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(subject)[:16],
                ),
            ),
            ContentBlock(
                type=BlockType.METADATA,
                text=header_text,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    heading_path=[subject, "Email Headers"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(header_text)[:16],
                ),
            ),
        ]
        for idx, para in enumerate([p.strip() for p in re.split(r"\n{2,}", body) if p.strip()], start=1):
            blocks.append(
                ContentBlock(
                    type=BlockType.PARAGRAPH,
                    text=para,
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        line_start=idx,
                        line_end=idx,
                        heading_path=[subject],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(para)[:16],
                    ),
                )
            )
        return ParseResult(
            title=subject,
            source_type=SourceType.EMAIL,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            source_updated_at=date_str,
            metadata={"from": sender, "to": recipient, "message_count": 1},
        )

    def _parse_mbox(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        mbox = mailbox.mbox(str(file_path))
        blocks: List[ContentBlock] = []
        msg_count = 0
        for idx, msg in enumerate(mbox, start=1):
            msg_count += 1
            subject = str(msg.get("Subject") or f"Message #{idx}").strip()
            sender = str(msg.get("From") or "Unknown").strip()
            date_str = str(msg.get("Date") or "Unknown").strip()
            body = _extract_email_body(msg)
            blocks.append(
                ContentBlock(
                    type=BlockType.HEADING,
                    level=2,
                    text=f"[{idx}] {subject}",
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        page=idx,
                        heading_path=[file_path.stem, subject],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(subject)[:16],
                    ),
                )
            )
            full_txt = f"From: {sender} | Date: {date_str}\n\n{body}".strip()
            blocks.append(
                ContentBlock(
                    type=BlockType.PARAGRAPH,
                    text=full_txt,
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        page=idx,
                        heading_path=[file_path.stem, subject],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(full_txt)[:16],
                    ),
                )
            )
        mbox.close()
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.EMAIL,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            page_count=msg_count,
            source_updated_at=updated_at,
            metadata={"message_count": msg_count},
        )

    def _parse_epub(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        blocks: List[ContentBlock] = []
        chapter_num = 0
        with zipfile.ZipFile(file_path, "r") as zf:
            html_entries = sorted(
                n for n in zf.namelist()
                if n.lower().endswith((".xhtml", ".html", ".htm")) and not n.startswith("__MACOSX")
            )
            for entry in html_entries:
                chapter_num += 1
                raw_html = zf.read(entry).decode("utf-8", errors="replace")
                soup = BeautifulSoup(raw_html, "lxml")
                for tag in soup(["script", "style", "nav"]):
                    tag.decompose()
                h_el = soup.find(["h1", "h2", "title"])
                ch_title = h_el.get_text(" ", strip=True) if h_el else f"Chapter {chapter_num}"
                blocks.append(
                    ContentBlock(
                        type=BlockType.HEADING,
                        level=2,
                        text=ch_title,
                        provenance=Provenance(
                            source_id=source_id,
                            original_uri=uri,
                            file_path=entry,
                            page=chapter_num,
                            heading_path=[file_path.stem, ch_title],
                            parser_name=self.name,
                            parser_version=self.version,
                            content_hash=content_sha256(ch_title)[:16],
                        ),
                    )
                )
                for p in soup.find_all(["p", "li"]):
                    txt = p.get_text(" ", strip=True)
                    if not txt:
                        continue
                    blocks.append(
                        ContentBlock(
                            type=BlockType.PARAGRAPH,
                            text=txt,
                            provenance=Provenance(
                                source_id=source_id,
                                original_uri=uri,
                                file_path=entry,
                                page=chapter_num,
                                heading_path=[file_path.stem, ch_title],
                                parser_name=self.name,
                                parser_version=self.version,
                                content_hash=content_sha256(txt)[:16],
                            ),
                        )
                    )
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.EPUB,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            page_count=chapter_num,
            source_updated_at=updated_at,
            metadata={"chapters": chapter_num},
        )

    def _parse_rtf(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        raw, enc = read_text_smart(file_path)
        text = _strip_rtf(raw)
        blocks: List[ContentBlock] = []
        for idx, para in enumerate([p.strip() for p in text.split("\n\n") if p.strip()], start=1):
            blocks.append(
                ContentBlock(
                    type=BlockType.PARAGRAPH,
                    text=para,
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        line_start=idx,
                        line_end=idx,
                        heading_path=[file_path.stem],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(para)[:16],
                    ),
                )
            )
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.RTF,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            source_updated_at=updated_at,
            metadata={"detected_encoding": enc},
        )

    def _parse_jsonl(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        """O(1)-memory streaming JSONL/NDJSON parser."""
        enc = detect_file_encoding(file_path)
        total_records = 0
        malformed = 0
        keys_seen: set[str] = set()
        sample_records: List[str] = []

        with file_path.open("r", encoding=enc, errors="replace") as f:
            for ln in f:
                s = ln.strip()
                if not s:
                    continue
                total_records += 1
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        keys_seen.update(str(k) for k in obj.keys())
                    if len(sample_records) < 100:
                        sample_records.append(json.dumps(obj, ensure_ascii=False))
                except json.JSONDecodeError:
                    malformed += 1

        summary = (
            f"JSONL Dataset `{file_path.name}`: {total_records:,} records (streamed). "
            f"Keys: {', '.join(sorted(keys_seen)[:25]) or 'N/A'}."
        )
        blocks = [
            ContentBlock(
                type=BlockType.METADATA,
                text=summary,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    row_range=f"1-{total_records}",
                    heading_path=["JSONL Schema Summary"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(summary)[:16],
                ),
            )
        ]
        if sample_records:
            payload = "\n".join(sample_records)
            blocks.append(
                ContentBlock(
                    type=BlockType.CODE,
                    language="json",
                    text=f"```jsonl\n{payload}\n```",
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        file_path=file_path.name,
                        line_start=1,
                        line_end=len(sample_records),
                        heading_path=["JSONL Sample Records"],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(payload)[:16],
                    ),
                )
            )
        warnings = []
        if malformed:
            warnings.append(f"Skipped {malformed} malformed JSONL line(s).")
        if total_records > 100:
            warnings.append(f"JSONL contains {total_records:,} records; emitted schema summary + first 100 records.")
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.JSONL,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={"record_count": total_records, "keys": sorted(keys_seen), "detected_encoding": enc},
        )

    def _parse_xml(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        raw, enc = read_text_smart(file_path)
        soup = BeautifulSoup(raw, "xml")
        tags = sorted({t.name for t in soup.find_all() if t.name})[:30]
        summary = f"XML Document `{file_path.name}`: {len(tags)} distinct tag(s) ({', '.join(tags[:12])})."
        text_body = soup.get_text("\n", strip=True)
        blocks = [
            ContentBlock(
                type=BlockType.METADATA,
                text=summary,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    heading_path=["XML Structure"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(summary)[:16],
                ),
            ),
            ContentBlock(
                type=BlockType.PARAGRAPH,
                text=text_body or raw[:4000],
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    line_start=1,
                    line_end=max(1, len(raw.splitlines())),
                    heading_path=["XML Content"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(text_body or raw[:4000])[:16],
                ),
            ),
        ]
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.XML,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            source_updated_at=updated_at,
            metadata={"tags": tags, "detected_encoding": enc},
        )

    def _parse_yaml(self, source_id: str, file_path: Path, uri: str, updated_at: str) -> ParseResult:
        raw, enc = read_text_smart(file_path)
        warnings: List[str] = []
        try:
            parsed = yaml.safe_load(raw)
            if isinstance(parsed, dict):
                summary = f"YAML Mapping `{file_path.name}` with {len(parsed)} top-level keys: {', '.join(str(k) for k in list(parsed.keys())[:20])}."
            elif isinstance(parsed, list):
                summary = f"YAML Sequence `{file_path.name}` with {len(parsed)} items."
            else:
                summary = f"YAML Document `{file_path.name}`."
        except yaml.YAMLError as exc:
            summary = f"Malformed YAML `{file_path.name}`: {exc}"
            warnings.append(f"YAML parse warning: {exc}")

        blocks = [
            ContentBlock(
                type=BlockType.METADATA,
                text=summary,
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    heading_path=["YAML Summary"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(summary)[:16],
                ),
            ),
            ContentBlock(
                type=BlockType.CODE,
                language="yaml",
                text=f"```yaml\n{raw}\n```",
                provenance=Provenance(
                    source_id=source_id,
                    original_uri=uri,
                    file_path=file_path.name,
                    line_start=1,
                    line_end=max(1, len(raw.splitlines())),
                    heading_path=["YAML Payload"],
                    parser_name=self.name,
                    parser_version=self.version,
                    content_hash=content_sha256(raw)[:16],
                ),
            ),
        ]
        return ParseResult(
            title=file_path.stem,
            source_type=SourceType.YAML,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at=updated_at,
            metadata={"detected_encoding": enc},
        )
