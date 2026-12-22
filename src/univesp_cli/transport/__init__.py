"""HTTP transport and UNIVESP SAML/Moodle authentication layer."""

from __future__ import annotations

from univesp_cli.transport.auth import AvaTransport, detect_auth_route
from univesp_cli.transport.http import SafeHttpClient

__all__ = ["AvaTransport", "SafeHttpClient", "detect_auth_route"]
