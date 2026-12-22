"""Typed exception hierarchy mapped to semantic POSIX exit codes."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Semantic exit codes for scripting and CI/agent integration."""

    OK = 0
    ERROR = 1
    AUTH_ERROR = 2
    NETWORK_ERROR = 3
    NOT_FOUND = 4
    SECURITY_ERROR = 5
    API_ERROR = 6
    AMBIGUOUS_ERROR = 7


class UnivespError(Exception):
    """Base exception for all univesp-cli errors."""

    exit_code: ExitCode = ExitCode.ERROR

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class AuthError(UnivespError):
    """Authentication failed, missing credentials, or unsupported SSO/MFA."""

    exit_code: ExitCode = ExitCode.AUTH_ERROR


class SessionExpiredError(AuthError):
    """Cached session expired or was rejected by Moodle."""


class BotCheckError(AuthError):
    """CAPTCHA, Turnstile, or anti-bot gate encountered (fail-closed)."""


class NetworkError(UnivespError):
    """Network timeout, DNS error, TLS failure, or HTTP 5xx after retries."""

    exit_code: ExitCode = ExitCode.NETWORK_ERROR


class NotFoundError(UnivespError):
    """Requested course, module, discussion, or resource was not found."""

    exit_code: ExitCode = ExitCode.NOT_FOUND


class AmbiguousMatchError(UnivespError):
    """A fuzzy course or item query matched multiple candidates."""

    exit_code: ExitCode = ExitCode.AMBIGUOUS_ERROR

    def __init__(self, message: str, *, candidates: list[str], hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.candidates = candidates


class SecurityError(UnivespError):
    """Security boundary violated (disallowed host, non-HTTPS, path traversal, size cap)."""

    exit_code: ExitCode = ExitCode.SECURITY_ERROR


class MoodleApiError(UnivespError):
    """Moodle AJAX web service returned an error payload."""

    exit_code: ExitCode = ExitCode.API_ERROR

    def __init__(
        self,
        message: str,
        *,
        method: str | None = None,
        errorcode: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message, hint=hint)
        self.method = method
        self.errorcode = errorcode


class ParseError(UnivespError):
    """Unexpected HTML or JSON structure from AVA UNIVESP."""

    exit_code: ExitCode = ExitCode.API_ERROR
