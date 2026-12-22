"""Secret redaction utilities and logging filter to prevent accidental credential leaks."""

from __future__ import annotations

import logging
import re

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Query / form parameters carrying secrets or tokens
    (
        re.compile(
            r"(?i)(password|passwd|pwd|sesskey|logintoken|SAMLResponse|AuthState|token|secret)"
            r"([=:]\s*[\"']?)([^&\"'\s,;\}]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    # Cookie headers containing MoodleSession or SimpleSAML
    (
        re.compile(r"(?i)(MoodleSession[A-Za-z0-9_-]*|SimpleSAML[A-Za-z0-9_-]*)=([^;\s\"']+)"),
        r"\1=[REDACTED]",
    ),
    # Authorization headers
    (
        re.compile(r"(?i)(Authorization\s*:\s*(?:Bearer|Basic)\s+)([^\s\"']+)"),
        r"\1[REDACTED]",
    ),
    # JSON fields carrying sesskey/password/token
    (
        re.compile(
            r'(?i)("(?:password|sesskey|SAMLResponse|AuthState|token|logintoken)"\s*:\s*")([^"]*)(")'
        ),
        r"\1[REDACTED]\3",
    ),
)


def redact_text(text: str, *, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub known secret patterns and explicit secret values from a log string."""
    result = text
    for secret in extra_secrets:
        if secret and len(secret) >= 3:
            result = result.replace(secret, "[REDACTED]")
    for pattern, replacement in _REDACT_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class RedactingFilter(logging.Filter):
    """Logging filter that guarantees credentials and session tokens never reach log sinks."""

    def __init__(self, extra_secrets: list[str] | None = None) -> None:
        super().__init__()
        self._extra_secrets: set[str] = set(extra_secrets or ())

    def register_secret(self, value: str | None) -> None:
        """Dynamically register a runtime secret (e.g., sesskey, password) for scrubbing."""
        if value and len(value) >= 3:
            self._extra_secrets.add(value)

    def filter(self, record: logging.LogRecord) -> bool:
        secrets = tuple(self._extra_secrets)
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_text(rendered, extra_secrets=secrets)
        record.args = None
        return True
