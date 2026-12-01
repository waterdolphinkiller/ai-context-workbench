"""Security and Privacy Guardrails for Local-First AI Context Workbench (v2.3.0 Red-Team Hardened).

Enforces:
- SSRF protection (scheme allowlist, localhost/metadata blocking, IPv4/IPv6 + octal/hex/decimal/shortened IP blocking)
- ZIP / Office archive bomb limits (max size, max compression ratio, max depth/entries, path traversal)
- Secret & sensitive credential redaction (API keys, JWTs, DB connection URIs, .env passwords, private keys)
- Strict sandbox path traversal prevention for MCP / local file access
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import zipfile
from pathlib import Path
from typing import List, Tuple
from urllib.parse import urlparse


class SecurityViolationError(ValueError):
    """Raised when an input violates local-first security boundaries."""


ALLOWED_URL_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
    "0.0.0.0",
    "::1",
}

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # 250 MB
MAX_ARCHIVE_ENTRIES = 5000
MAX_ARCHIVE_COMPRESSION_RATIO = 100.0
MAX_ARCHIVE_PATH_DEPTH = 20

# High-precision secret patterns for Context Pack export sanitization
SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe_live_key", re.compile(r"\bsk_live_[0-9a-zA-Z]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("db_uri_secret", re.compile(r"((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp)://[^:\s/@]+:)([^@\s]+)(@)")),
    ("env_secret", re.compile(r"(?i)(\b[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY)\s*=\s*['\"]?)([^\s'\"#]{6,})(['\"]?)")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("us_ssn", re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")),
    ("bearer_token", re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]{24,}={0,2}")),
    # 13-19 digits starting with a card-network prefix (3/4/5/6), optionally grouped by spaces or dashes.
    # Matches are only redacted when they also pass the Luhn checksum, see _redact_payment_cards.
    ("payment_card", re.compile(r"(?<![\d-])[3-6]\d{3}(?:[ -]?\d){9,15}(?![\d-])")),
]


def _luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _redact_payment_cards(text: str, pattern: re.Pattern[str]) -> Tuple[str, int]:
    count = 0

    def _sub(m: re.Match[str]) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            count += 1
            return "[REDACTED_PAYMENT_CARD]"
        return m.group(0)

    return pattern.sub(_sub, text), count


def _is_private_or_reserved_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _try_parse_obfuscated_ipv4(hostname: str) -> str | None:
    """Detect obfuscated IPv4 notations: decimal integer (2130706433), hex (0x7f000001), octal (0177.0.0.1), or shortened (127.1)."""
    # Pure integer or hex literal
    if re.fullmatch(r"(?:0x[0-9a-f]+|\d+)", hostname):
        try:
            num = int(hostname, 0)
            if 0 <= num <= 0xFFFFFFFF:
                return str(ipaddress.IPv4Address(num))
        except ValueError:
            pass
    # Dotted numeric forms (octal / hex / shortened 2- or 3-part IPv4 via POSIX inet_aton)
    if re.fullmatch(r"[0-9a-fx.]+", hostname) and "." in hostname:
        try:
            packed = socket.inet_aton(hostname)
            return str(ipaddress.IPv4Address(packed))
        except OSError:
            pass
    return None


def validate_external_url(url: str, resolve_dns: bool = True) -> str:
    """Validate an external URL against SSRF attacks (including octal/hex/decimal IP obfuscation)."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
        raise SecurityViolationError(
            f"Blocked URL scheme '{parsed.scheme}'. Only http and https are allowed."
        )
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise SecurityViolationError("URL must include a valid hostname.")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise SecurityViolationError(f"Blocked internal or metadata hostname: '{hostname}'.")

    # Standard IPv4/IPv6 literal check
    is_ip_literal = False
    try:
        ipaddress.ip_address(hostname)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False

    if is_ip_literal:
        if _is_private_or_reserved_ip(hostname):
            raise SecurityViolationError(f"Blocked private or reserved IP address: '{hostname}'.")
        return parsed.geturl()

    # Obfuscated IPv4 literal check (octal 0177.0.0.1, decimal 2130706433, hex 0x7f000001, shortened 127.1)
    obf_ip = _try_parse_obfuscated_ipv4(hostname)
    if obf_ip is not None:
        if _is_private_or_reserved_ip(obf_ip):
            raise SecurityViolationError(
                f"Blocked obfuscated private/loopback IP '{hostname}' (resolves to '{obf_ip}')."
            )
        return parsed.geturl()

    # DNS resolution check
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
            for info in infos:
                addr = info[4][0]
                if _is_private_or_reserved_ip(addr):
                    raise SecurityViolationError(
                        f"Blocked SSRF target: hostname '{hostname}' resolves to private IP '{addr}'."
                    )
        except socket.gaierror:
            pass

    return parsed.geturl()


def validate_archive_safety(file_path: Path) -> None:
    """Inspect ZIP / Office (.docx, .xlsx, .pptx) archives for ZIP bombs and path traversal."""
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    file_size = file_path.stat().st_size
    if file_size > MAX_UPLOAD_BYTES:
        raise SecurityViolationError(
            f"File size {file_size} exceeds maximum limit of {MAX_UPLOAD_BYTES} bytes."
        )
    if not zipfile.is_zipfile(file_path):
        return

    with zipfile.ZipFile(file_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise SecurityViolationError(
                f"Archive contains {len(infos)} entries (limit: {MAX_ARCHIVE_ENTRIES})."
            )
        total_uncompressed = 0
        total_compressed = 0
        for info in infos:
            norm = os.path.normpath(info.filename)
            if ".." in Path(info.filename).parts or norm.startswith("..") or os.path.isabs(info.filename):
                raise SecurityViolationError(f"Archive path traversal detected: '{info.filename}'.")
            depth = len(Path(info.filename).parts)
            if depth > MAX_ARCHIVE_PATH_DEPTH:
                raise SecurityViolationError(
                    f"Archive nesting depth {depth} exceeds limit {MAX_ARCHIVE_PATH_DEPTH}."
                )
            total_uncompressed += info.file_size
            total_compressed += max(info.compress_size, 1)
            if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                raise SecurityViolationError(
                    f"Archive uncompressed size exceeds {MAX_ARCHIVE_UNCOMPRESSED_BYTES} bytes."
                )
        if total_compressed > 0 and (total_uncompressed / total_compressed) > MAX_ARCHIVE_COMPRESSION_RATIO:
            raise SecurityViolationError(
                f"Suspicious compression ratio ({total_uncompressed / total_compressed:.1f}x) exceeds safety limit."
            )


def validate_sandbox_path(target_path: Path, allowed_root: Path) -> Path:
    """Ensure a filesystem path remains strictly inside an authorized sandbox root."""
    resolved_root = allowed_root.resolve()
    resolved_target = target_path.resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise SecurityViolationError(
            f"Path '{resolved_target}' escapes authorized sandbox directory '{resolved_root}'."
        ) from exc
    return resolved_target


def redact_secrets(text: str) -> Tuple[str, int]:
    """Redact API keys, JWTs, DB URI passwords, .env secrets, and private keys before export."""
    redacted = text
    count = 0
    for label, pattern in SECRET_PATTERNS:
        if label == "bearer_token":
            redacted, n = pattern.subn(r"\1[REDACTED_TOKEN]", redacted)
        elif label == "db_uri_secret":
            redacted, n = pattern.subn(r"\1[REDACTED_DB_PASSWORD]\3", redacted)
        elif label == "env_secret":
            redacted, n = pattern.subn(r"\1[REDACTED_ENV_SECRET]\3", redacted)
        elif label == "payment_card":
            redacted, n = _redact_payment_cards(redacted, pattern)
        else:
            redacted, n = pattern.subn(f"[REDACTED_{label.upper()}]", redacted)
        count += n
    return redacted, count
