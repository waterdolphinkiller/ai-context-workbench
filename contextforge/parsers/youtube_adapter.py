"""YouTube & Video Transcript Parser Adapter (VTT, SRT, Timestamped Text, and YouTube URLs)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from contextforge.models import BlockType, ContentBlock, Provenance, SourceType, content_sha256
from contextforge.parsers.base import ParseResult, ParserAdapter
from contextforge.security import validate_external_url


def extract_youtube_video_id(url: str) -> Optional[str]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be"}:
        return parsed.path.strip("/").split("/")[0] or None
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            return parts[1]
    return None


class YouTubeTranscriptAdapter(ParserAdapter):
    """Parses YouTube / video transcripts (WebVTT, SRT, or timestamped text) with exact timestamp provenance."""

    name = "youtube-transcript"
    version = "1.0.0"
    supported_types = {SourceType.YOUTUBE}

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
        opts = options or {}
        uri = url or original_uri or (str(file_path) if file_path else "")
        video_id = extract_youtube_video_id(uri) if uri.startswith("http") else None
        if uri.startswith("http"):
            validate_external_url(uri, resolve_dns=False)

        transcript_text = raw_text
        if transcript_text is None and file_path is not None:
            transcript_text = file_path.read_text(encoding="utf-8", errors="replace")

        title = opts.get("title") or (f"YouTube Video ({video_id})" if video_id else (file_path.stem if file_path else "Video Transcript"))
        is_auto_caption = bool(opts.get("is_auto_caption", False))
        asr_engine = opts.get("asr_engine", "caption-track")

        blocks: List[ContentBlock] = []
        warnings: List[str] = []

        if not transcript_text or not transcript_text.strip():
            warnings.append(
                "No transcript text supplied or fetched locally. Provide a VTT/SRT subtitle file or enable yt-dlp/Whisper integration."
            )
            return ParseResult(
                title=title,
                source_type=SourceType.YOUTUBE,
                parser_name=self.name,
                parser_version=self.version,
                blocks=blocks,
                warnings=warnings,
                metadata={
                    "video_id": video_id,
                    "is_auto_caption": is_auto_caption,
                    "asr_engine": asr_engine,
                },
            )

        segments = self._parse_timestamped_segments(transcript_text)
        for seg in segments:
            text = seg["text"].strip()
            if not text:
                continue
            blocks.append(
                ContentBlock(
                    type=BlockType.TRANSCRIPT,
                    text=f"[{seg['start']}] {text}",
                    metadata={
                        "video_id": video_id,
                        "is_auto_caption": is_auto_caption,
                        "asr_engine": asr_engine,
                    },
                    provenance=Provenance(
                        source_id=source_id,
                        original_uri=uri,
                        timestamp_start=seg["start"],
                        timestamp_end=seg.get("end"),
                        heading_path=[title, f"Timestamp {seg['start']}"],
                        parser_name=self.name,
                        parser_version=self.version,
                        content_hash=content_sha256(text)[:16],
                    ),
                )
            )

        return ParseResult(
            title=title,
            source_type=SourceType.YOUTUBE,
            parser_name=self.name,
            parser_version=self.version,
            blocks=blocks,
            warnings=warnings,
            source_updated_at="Unknown",
            metadata={
                "video_id": video_id,
                "segment_count": len(blocks),
                "is_auto_caption": is_auto_caption,
                "asr_engine": asr_engine,
            },
        )

    def _parse_timestamped_segments(self, text: str) -> List[Dict[str, Optional[str]]]:
        lines = text.replace("\r\n", "\n").splitlines()
        segments: List[Dict[str, Optional[str]]] = []

        # Pattern 1: VTT / SRT cues (00:00:01.000 --> 00:00:04.500)
        cue_re = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)")
        # Pattern 2: Inline [00:01:23] or 01:23 text
        inline_re = re.compile(r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s+(.+)$")

        i = 0
        while i < len(lines):
            ln = lines[i].strip()
            if not ln or ln == "WEBVTT" or ln.isdigit():
                i += 1
                continue

            m_cue = cue_re.match(ln)
            if m_cue:
                start, end = m_cue.group(1).replace(",", "."), m_cue.group(2).replace(",", ".")
                i += 1
                body: List[str] = []
                while i < len(lines) and lines[i].strip():
                    clean_ln = re.sub(r"<[^>]+>", "", lines[i].strip())
                    body.append(clean_ln)
                    i += 1
                if body:
                    segments.append({"start": start, "end": end, "text": " ".join(body)})
                continue

            m_inline = inline_re.match(ln)
            if m_inline:
                segments.append({"start": m_inline.group(1), "end": None, "text": m_inline.group(2)})
                i += 1
                continue

            # Fallback plain transcript line
            segments.append({"start": "00:00", "end": None, "text": ln})
            i += 1

        return segments
