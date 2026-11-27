"""Smart Multi-Encoding Detection for Real-World Dirty Files (UTF-8-BOM, GB18030/GBK, Big5, UTF-16, CP1252)."""

from __future__ import annotations

import codecs
from pathlib import Path
from typing import Tuple

CANDIDATE_ENCODINGS = ("utf-8", "gb18030", "big5", "cp1252", "latin-1")


def detect_file_encoding(file_path: Path, sample_bytes: int = 65536) -> str:
    """Detect text file encoding cleanly without external dependencies."""
    raw = file_path.read_bytes()[:sample_bytes]
    if not raw:
        return "utf-8"

    # BOM checks first
    if raw.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    if raw.startswith(codecs.BOM_UTF32_LE) or raw.startswith(codecs.BOM_UTF32_BE):
        return "utf-32"

    for enc in CANDIDATE_ENCODINGS:
        try:
            raw.decode(enc, errors="strict")
            return enc
        except UnicodeDecodeError:
            continue
    return "utf-8"


def read_text_smart(file_path: Path) -> Tuple[str, str]:
    """Read a text file with automatic encoding sniffing. Returns (text, detected_encoding)."""
    enc = detect_file_encoding(file_path)
    try:
        text = file_path.read_text(encoding=enc, errors="strict")
        return text, enc
    except UnicodeDecodeError:
        return file_path.read_text(encoding=enc, errors="replace"), f"{enc} (lossy)"
