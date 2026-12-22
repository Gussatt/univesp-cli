"""Authentication and transport tests: route detection, SAML SSO, retries, auto-reauth, fail-closed."""

from __future__ import annotations

import httpx
import pytest

from univesp_cli.config import Settings
from univesp_cli.exceptions import AuthError, BotCheckError, SecurityError
from univesp_cli.models import AuthRoute
from univesp_cli.security.credentials import Credentials, SecretStr
from univesp_cli.security.session_store import EncryptedSessionStore
from univesp_cli.transport.auth import AvaTransport, detect_auth_route
from univesp_cli.transport.http import SafeHttpClient


class TestRouteDetection:
    @pytest.mark.parametrize(
        ("username", "expected"),
        [
            ("20000001@aluno.univesp.br", AuthRoute.ALUNO_SAML),
            ("ALUNO@ALUNO.UNIVESP.BR", AuthRoute.ALUNO_SAML),
            ("123.456.789-00", AuthRoute.LOCAL),
            ("12345678900", AuthRoute.LOCAL),
            ("someone@gmail.com", AuthRoute.LOCAL),
            ("staff@univesp.br", AuthRoute.MICROSOFT_SSO_ADMIN),
            ("host@tv.univesp.br", AuthRoute.MICROSOFT_SSO_ADMIN),
            ("tutor@mediador.univesp.br", AuthRoute.MICROSOFT_SSO_ACADEMIC),
            ("custom@sub.univesp.br", AuthRoute.MICROSOFT_SSO_ACADEMIC),
        ],
    )
    def test_detect_auth_route(self, username: str, expected: AuthRoute) -> None:
        assert detect_auth_route(username) == expected

    def test_invalid_username_rejected(self) -> None:
        with pytest.raises(AuthError):
            detect_auth_route("")
        with pytest.raises(AuthError):
            detect_auth_route("ab")


class TestSamlAuthAndTransport:
    def test_full_saml_login_and_session_reuse(self, tmp_settings: Settings) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(f"{request.method} {request.url}")
            url_str = str(request.url)
            if "/custom/univesp_saml.php" in url_str:
                return httpx.Response(
                    302,
                    headers={
                        "Location": "https://login.univesp.br/simplesaml/module.php/core/loginuserpass.php?AuthState=xyz"
                    },
                )
            if "login.univesp.br" in url_str and request.method == "GET":
                return httpx.Response(
                    200,
                    text=(
                        '<form method="post" action="?">'
                        '<input type="hidden" name="AuthState" value="xyz">'
                        '<input type="text" name="username">'
                        '<input type="password" name="password">'
                        "</form>"
                    ),
                )
            if "login.univesp.br" in url_str and request.method == "POST":
                return httpx.Response(
                    200,
                    text=(
                        '<form method="post" action="https://ava.univesp.br/auth/mo_saml/index.php">'
                        '<input type="hidden" name="SAMLResponse" value="FAKE_SAML_ASSERTION">'
                        '<input type="hidden" name="RelayState" value="https://ava.univesp.br/my/">'
                        "</form>"
                    ),
                )
            if "/auth/mo_saml/index.php" in url_str:
                return httpx.Response(
                    302,
                    headers={
                        "Location": "https://ava.univesp.br/my/",
                        "Set-Cookie": "MoodleSession=VALID_COOKIE; Path=/; Secure",
                    },
                )
            if url_str.endswith("/my/"):
                return httpx.Response(
                    200,
                    text='<html><script>M.cfg={"sesskey":"GOODKEY999","userId":10001};</script></html>',
                )
            if "/lib/ajax/service.php" in url_str:
                return httpx.Response(
                    200,
                    json=[{"error": False, "data": [{"id": 10001, "fullname": "Test Student"}]}],
                )
            return httpx.Response(404)

        mock_http = SafeHttpClient(tmp_settings, transport=httpx.MockTransport(handler))
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        creds = Credentials(username="20000001@aluno.univesp.br", password=SecretStr("secret"))

        transport = AvaTransport(tmp_settings, http_client=mock_http, session_store=store)
        session = transport.login(credentials=creds, persist=True)
        assert session.userid == 10001
        assert session.sesskey == "GOODKEY999"

        # New transport instance loads cached session and calls AJAX without hitting login.univesp.br
        calls.clear()
        mock_http2 = SafeHttpClient(tmp_settings, transport=httpx.MockTransport(handler))
        transport2 = AvaTransport(tmp_settings, http_client=mock_http2, session_store=store)
        data = transport2.ajax("core_user_get_users_by_field", {"field": "id", "values": ["10001"]})
        assert data[0]["fullname"] == "Test Student"
        assert not any("login.univesp.br" in c for c in calls)

    def test_cross_host_redirect_during_auth_is_blocked(self, tmp_settings: Settings) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": "https://attacker.evil/steal"})

        mock_http = SafeHttpClient(tmp_settings, transport=httpx.MockTransport(handler))
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        transport = AvaTransport(tmp_settings, http_client=mock_http, session_store=store)
        creds = Credentials(username="20000001@aluno.univesp.br", password=SecretStr("secret"))
        with pytest.raises(SecurityError):
            transport.login(credentials=creds)

    def test_bot_check_fails_closed(self, tmp_settings: Settings) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                text='<div class="cf-turnstile" data-sitekey="abc">Verify you are human</div>',
            )

        mock_http = SafeHttpClient(tmp_settings, transport=httpx.MockTransport(handler))
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        transport = AvaTransport(tmp_settings, http_client=mock_http, session_store=store)
        creds = Credentials(username="20000001@aluno.univesp.br", password=SecretStr("secret"))
        with pytest.raises(BotCheckError):
            transport.login(credentials=creds)

    def test_microsoft_sso_domain_fails_closed(self, tmp_settings: Settings) -> None:
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        transport = AvaTransport(tmp_settings, session_store=store)
        creds = Credentials(username="prof@univesp.br", password=SecretStr("secret"))
        with pytest.raises(AuthError, match="Microsoft SSO"):
            transport.login(credentials=creds)

    def test_retry_on_transient_503_and_auto_reauth_on_invalidsesskey(
        self,
        tmp_settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("UNIVESP_USERNAME", "20000001@aluno.univesp.br")
        monkeypatch.setenv("UNIVESP_PASSWORD", "secret")
        ajax_attempts = 0
        idp_flaky = True

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal ajax_attempts, idp_flaky
            url_str = str(request.url)
            if "/lib/ajax/service.php" in url_str:
                ajax_attempts += 1
                if ajax_attempts == 1:
                    return httpx.Response(
                        200,
                        json=[
                            {
                                "error": True,
                                "exception": {"errorcode": "invalidsesskey", "message": "Expired"},
                            }
                        ],
                    )
                return httpx.Response(200, json=[{"error": False, "data": {"ok": True}}])
            if "/custom/univesp_saml.php" in url_str:
                if idp_flaky:
                    idp_flaky = False
                    return httpx.Response(503, text="Temporary Unavailable")
                return httpx.Response(
                    200,
                    text='<script>M.cfg={"sesskey":"FRESH_KEY","userId":10001};</script>',
                )
            return httpx.Response(404)

        mock_http = SafeHttpClient(tmp_settings, transport=httpx.MockTransport(handler))
        monkeypatch.setattr(mock_http, "_backoff_delay", lambda *_a, **_kw: 0.0)
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        import time

        from univesp_cli.security.session_store import CachedSession

        store.save(
            CachedSession(
                userid=10001,
                username="20000001@aluno.univesp.br",
                sesskey="STALE_KEY",
                expires_at=time.time() + 3600,
            )
        )
        transport = AvaTransport(tmp_settings, http_client=mock_http, session_store=store)
        res = transport.ajax("core_course_get_recent_courses", {})
        assert res == {"ok": True}
        assert transport.sesskey == "FRESH_KEY"
        assert ajax_attempts == 2
