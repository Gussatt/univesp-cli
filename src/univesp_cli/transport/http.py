"""Resilient, redirect-validating HTTPS transport built on httpx."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from univesp_cli.config import Settings
from univesp_cli.exceptions import NetworkError, SecurityError
from univesp_cli.security.session_store import CachedCookie
from univesp_cli.security.url_guard import validate_download_url

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 10


class SafeHttpClient:
    """HTTPS-only client with per-hop redirect validation and exponential-backoff retries.

    Never auto-follows redirects blindly: every redirect Location is validated through
    ``url_validator`` before the next hop is requested, preventing SSRF and cross-host
    cookie exfiltration.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings
        timeout = httpx.Timeout(
            timeout=settings.timeout_seconds,
            connect=settings.connect_timeout_seconds,
        )
        self._client = httpx.Client(
            verify=True,
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": settings.user_agent},
            transport=transport,
        )
        # Separate cookie-free client for external/CDN asset downloads
        self._anon_client = httpx.Client(
            verify=True,
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": settings.user_agent},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()
        self._anon_client.close()

    def __enter__(self) -> SafeHttpClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def load_cookies(self, cookies: list[CachedCookie]) -> None:
        """Restore persisted cookies into the session cookie jar."""
        self._client.cookies.clear()
        for c in cookies:
            self._client.cookies.set(
                name=c.name,
                value=c.value,
                domain=c.domain,
                path=c.path,
            )

    def export_cookies(self, *, allowed_domains: frozenset[str]) -> list[CachedCookie]:
        """Export cookies strictly filtered to allowlisted domains."""
        exported: list[CachedCookie] = []
        for cookie in self._client.cookies.jar:
            dom = (cookie.domain or "").lstrip(".").lower()
            if dom in allowed_domains and cookie.value is not None:
                exported.append(
                    CachedCookie(
                        name=cookie.name,
                        value=cookie.value,
                        domain=dom,
                        path=cookie.path or "/",
                        secure=bool(cookie.secure),
                        expires=int(cookie.expires) if cookie.expires else None,
                    )
                )
        return exported

    def clear_cookies(self) -> None:
        self._client.cookies.clear()

    def _send_with_retry(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        data: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        max_attempts = max(1, self.settings.max_retries + 1)
        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            try:
                response = client.request(
                    method=method,
                    url=url,
                    data=data,
                    json=json_body,
                    headers=headers,
                )
                if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts - 1:
                    delay = self._backoff_delay(attempt, response.headers.get("Retry-After"))
                    logger.debug(
                        "Retryable HTTP %d for %s; sleeping %.2fs (attempt %d/%d)",
                        response.status_code,
                        url,
                        delay,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(delay)
                    continue
                return response
            except (
                httpx.ConnectTimeout,
                httpx.ReadTimeout,
                httpx.ConnectError,
                httpx.RemoteProtocolError,
            ) as exc:
                last_exc = exc
                if attempt < max_attempts - 1:
                    delay = self._backoff_delay(attempt)
                    logger.debug(
                        "Transient network error (%s) for %s; sleeping %.2fs (attempt %d/%d)",
                        type(exc).__name__,
                        url,
                        delay,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(delay)
                    continue
                raise NetworkError(
                    f"Network request failed after {max_attempts} attempts: {exc}",
                    hint="Check your internet connection or try increasing UNIVESP_TIMEOUT.",
                ) from exc
            except httpx.HTTPError as exc:
                raise NetworkError(f"HTTP transport error: {exc}") from exc

        raise NetworkError(f"Network request failed: {last_exc}")

    @staticmethod
    def _backoff_delay(attempt: int, retry_after: str | None = None) -> float:
        if retry_after and retry_after.isdigit():
            return min(float(retry_after), 15.0)
        base = 0.75 * (2**attempt)
        jitter = random.uniform(0.0, 0.35)  # noqa: S311
        return min(base + jitter, 12.0)

    def request(
        self,
        method: str,
        url: str,
        *,
        url_validator: Callable[[str], str],
        data: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        max_redirects: int = _MAX_REDIRECTS,
    ) -> httpx.Response:
        """Perform a validated request, checking every redirect hop via ``url_validator``."""
        current_url = url_validator(url)
        current_method = method.upper()
        current_data = data
        current_json = json_body

        for _ in range(max_redirects + 1):
            resp = self._send_with_retry(
                self._client,
                current_method,
                current_url,
                data=current_data,
                json_body=current_json,
                headers=headers,
            )
            if resp.status_code not in _REDIRECT_STATUS_CODES:
                return resp

            location = resp.headers.get("Location")
            if not location:
                return resp

            next_url = urljoin(current_url, location)
            current_url = url_validator(next_url)

            # Standard RFC 9110 redirect semantics: 301/302/303 switch POST -> GET
            if resp.status_code in {301, 302, 303} and current_method == "POST":
                current_method = "GET"
                current_data = None
                current_json = None

        raise NetworkError(f"Exceeded maximum redirect limit ({max_redirects}) for {url}.")

    def download_to_file(
        self,
        url: str,
        destination: Path,
        *,
        allow_external: bool = False,
        max_bytes: int | None = None,
    ) -> tuple[int, str]:
        """Safely stream-download a URL to ``destination`` with host & size enforcement.

        Returns ``(bytes_written, content_type)``.
        """
        byte_limit = self.settings.max_download_bytes if max_bytes is None else max_bytes
        current_url, send_cookies = validate_download_url(url, allow_external=allow_external)

        for _ in range(_MAX_REDIRECTS + 1):
            client = self._client if send_cookies else self._anon_client
            try:
                with client.stream("GET", current_url) as resp:
                    if resp.status_code in _REDIRECT_STATUS_CODES:
                        location = resp.headers.get("Location")
                        if not location:
                            raise NetworkError(
                                f"Redirect without Location header from {current_url}"
                            )
                        next_url = urljoin(current_url, location)
                        current_url, send_cookies = validate_download_url(
                            next_url, allow_external=allow_external
                        )
                        continue

                    if resp.status_code >= 400:
                        raise NetworkError(
                            f"Download failed with HTTP {resp.status_code} for {current_url}"
                        )

                    content_length = resp.headers.get("Content-Length")
                    if (
                        content_length
                        and content_length.isdigit()
                        and int(content_length) > byte_limit
                    ):
                        raise SecurityError(
                            f"Remote file ({int(content_length)} bytes) exceeds "
                            f"max limit ({byte_limit} bytes).",
                            hint="Increase UNIVESP_MAX_DOWNLOAD_BYTES if you trust this file.",
                        )

                    destination.parent.mkdir(parents=True, exist_ok=True)
                    tmp_path = destination.with_suffix(destination.suffix + ".part")
                    written = 0
                    try:
                        with tmp_path.open("wb") as out:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                written += len(chunk)
                                if written > byte_limit:
                                    raise SecurityError(
                                        "Download aborted: exceeded max size limit "
                                        f"({byte_limit} bytes)."
                                    )
                                out.write(chunk)
                        tmp_path.replace(destination)
                    except Exception:
                        tmp_path.unlink(missing_ok=True)
                        raise

                    content_type = resp.headers.get("Content-Type", "application/octet-stream")
                    return written, content_type
            except (SecurityError, NetworkError):
                raise
            except httpx.HTTPError as exc:
                raise NetworkError(f"Download error for {current_url}: {exc}") from exc

        raise NetworkError(f"Exceeded maximum redirects downloading {url}.")
