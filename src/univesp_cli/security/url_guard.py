"""SSRF, redirect-exfiltration, and path-traversal guards."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from univesp_cli.config import (
    AUTH_ALLOWED_HOSTS,
    DOWNLOAD_ALLOWED_EXACT_HOSTS,
    DOWNLOAD_ALLOWED_HOST_SUFFIXES,
)
from univesp_cli.exceptions import SecurityError

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_WHITESPACE_RE = re.compile(r"\s+")


def _parse_and_check_https(url: str) -> tuple[str, str]:
    """Validate strict HTTPS URL with no userinfo and no IP-literal host."""
    if not url or not isinstance(url, str):
        raise SecurityError("Empty or invalid URL.")
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        raise SecurityError(
            f"Refusing non-HTTPS URL scheme '{parsed.scheme or 'none'}' for security.",
            hint="Only HTTPS URLs are permitted.",
        )
    if parsed.username or parsed.password:
        raise SecurityError("Refusing URL containing embedded credentials (userinfo).")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise SecurityError("URL is missing a valid hostname.")

    # Reject raw IP literals (prevents SSRF to loopback / cloud metadata 169.254.169.254)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise SecurityError(f"Refusing direct IP address host '{host}'.")

    if host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
        raise SecurityError(f"Refusing local/internal hostname '{host}'.")

    return host, parsed.geturl()


def validate_auth_url(url: str) -> str:
    """Allow URLs ONLY on strict UNIVESP authentication hosts (ava.univesp.br, login.univesp.br)."""
    host, clean_url = _parse_and_check_https(url)
    if host not in AUTH_ALLOWED_HOSTS:
        raise SecurityError(
            f"Blocked authentication request to untrusted host '{host}'.",
            hint=f"Allowed auth hosts: {', '.join(sorted(AUTH_ALLOWED_HOSTS))}",
        )
    return clean_url


def validate_ava_url(url: str) -> str:
    """Allow URLs ONLY on ava.univesp.br (protects MoodleSession cookies from cross-host leaks)."""
    host, clean_url = _parse_and_check_https(url)
    if host != "ava.univesp.br":
        raise SecurityError(
            f"Blocked authenticated AVA request to non-AVA host '{host}'.",
            hint="Session cookies are strictly pinned to ava.univesp.br.",
        )
    return clean_url


def validate_download_url(url: str, *, allow_external: bool = False) -> tuple[str, bool]:
    """Validate a file download URL.

    Returns ``(clean_url, send_ava_cookies)`` where ``send_ava_cookies`` is True ONLY for
    ``ava.univesp.br`` so session cookies are never sent to CDNs or third-party hosts.
    """
    host, clean_url = _parse_and_check_https(url)
    is_univesp = host in DOWNLOAD_ALLOWED_EXACT_HOSTS or any(
        host.endswith(suffix) for suffix in DOWNLOAD_ALLOWED_HOST_SUFFIXES
    )
    if not is_univesp and not allow_external:
        raise SecurityError(
            f"Blocked download from non-UNIVESP host '{host}'.",
            hint="Pass --allow-external to explicitly allow downloads outside *.univesp.br.",
        )
    send_ava_cookies = host == "ava.univesp.br"
    return clean_url, send_ava_cookies


def sanitize_filename(name: str, *, default: str = "download", max_length: int = 140) -> str:
    """Sanitize a server- or title-derived filename against traversal and control chars."""
    # Take only the final path component regardless of POSIX/Windows separators
    raw = name.replace("\\", "/").split("/")[-1]
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    raw = raw.replace("\x00", "").strip()
    raw = _SAFE_FILENAME_RE.sub("_", raw)
    raw = _WHITESPACE_RE.sub(" ", raw).strip(" ._-")
    if not raw or raw in {".", ".."}:
        return default
    if len(raw) > max_length:
        stem, dot, ext = raw.rpartition(".")
        if dot and len(ext) <= 10 and stem:
            keep = max_length - len(ext) - 1
            raw = f"{stem[:keep].rstrip(' ._-')}.{ext}"
        else:
            raw = raw[:max_length].rstrip(" ._-")
    return raw or default


def resolve_safe_destination(base_dir: Path, filename: str) -> Path:
    """Resolve a sanitized filename inside base_dir and assert strict path confinement."""
    resolved_base = base_dir.resolve()
    safe_name = sanitize_filename(filename)
    candidate = (resolved_base / safe_name).resolve()
    if not candidate.is_relative_to(resolved_base) or candidate == resolved_base:
        raise SecurityError(
            f"Path traversal attempt blocked for filename '{filename}'.",
        )
    return candidate
