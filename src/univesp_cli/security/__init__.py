"""Security primitives: redaction, URL/path guards, keyring, and encrypted session storage."""

from __future__ import annotations

from univesp_cli.security.credentials import Credentials, CredentialStore, SecretStr
from univesp_cli.security.redaction import RedactingFilter, redact_text
from univesp_cli.security.session_store import CachedCookie, CachedSession, EncryptedSessionStore
from univesp_cli.security.url_guard import (
    resolve_safe_destination,
    sanitize_filename,
    validate_auth_url,
    validate_ava_url,
    validate_download_url,
)

__all__ = [
    "CachedCookie",
    "CachedSession",
    "CredentialStore",
    "Credentials",
    "EncryptedSessionStore",
    "RedactingFilter",
    "SecretStr",
    "redact_text",
    "resolve_safe_destination",
    "sanitize_filename",
    "validate_auth_url",
    "validate_ava_url",
    "validate_download_url",
]
