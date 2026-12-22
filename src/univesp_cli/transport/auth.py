"""Domain-aware UNIVESP authenticator (SimpleSAMLphp + Local Moodle) & AvaTransport."""

from __future__ import annotations

import logging
import re
import time
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from univesp_cli.config import AUTH_ALLOWED_HOSTS, Settings
from univesp_cli.exceptions import (
    AuthError,
    BotCheckError,
    MoodleApiError,
    NetworkError,
    SessionExpiredError,
)
from univesp_cli.models import AuthRoute
from univesp_cli.security.credentials import Credentials, CredentialStore
from univesp_cli.security.redaction import RedactingFilter
from univesp_cli.security.session_store import CachedSession, EncryptedSessionStore
from univesp_cli.security.url_guard import validate_auth_url, validate_ava_url
from univesp_cli.transport.http import SafeHttpClient

logger = logging.getLogger(__name__)

_ADMIN_DOMAINS = frozenset({"univesp.br", "tv.univesp.br"})
_ACADEMIC_DOMAINS = frozenset(
    {
        "atendimento.univesp.br",
        "conteudista.univesp.br",
        "cursos.univesp.br",
        "mediador.univesp.br",
        "pedagogico.univesp.br",
        "polo.univesp.br",
        "pos.univesp.br",
    }
)

_BOT_CHECK_RE = re.compile(
    r"(g-recaptcha|h-captcha|cf-turnstile|challenges\.cloudflare\.com/turnstile|captcha-image)",
    re.IGNORECASE,
)
_SESSKEY_RE = re.compile(r'"sesskey"\s*:\s*"([^"]+)"')
_USERID_PATTERNS = (
    re.compile(r'"userId"\s*:\s*(\d+)'),
    re.compile(r'data-userid="(\d+)"'),
    re.compile(r"user/profile\.php\?id=(\d+)"),
)
_LOGIN_PATH_HINTS = (
    "/custom/univesp_login.php",
    "/login/index.php",
    "/simplesaml/",
)
_SESSION_ERROR_CODES = frozenset(
    {
        "invalidsesskey",
        "servicerequireslogin",
        "requireloginerror",
        "invalidlogin",
        "accessexception",
    }
)


def detect_auth_route(username: str) -> AuthRoute:
    """Detect UNIVESP authentication route mirroring ava.univesp.br/custom/univesp_login.php."""
    cleaned = username.strip().lower()
    if not cleaned:
        raise AuthError("Username cannot be empty.")

    if "@" not in cleaned:
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) < 3:
            raise AuthError(
                "Invalid username format.",
                hint="Provide your @aluno.univesp.br email, external email, or CPF.",
            )
        return AuthRoute.LOCAL

    parts = cleaned.split("@", 1)
    domain = parts[1].strip()
    if not domain or "." not in domain:
        raise AuthError(f"Invalid email domain in '{username}'.")

    if domain == "aluno.univesp.br":
        return AuthRoute.ALUNO_SAML
    if domain in _ADMIN_DOMAINS:
        return AuthRoute.MICROSOFT_SSO_ADMIN
    if domain in _ACADEMIC_DOMAINS or domain.endswith(".univesp.br"):
        return AuthRoute.MICROSOFT_SSO_ACADEMIC
    return AuthRoute.LOCAL


def _check_for_bot_gate(html_text: str) -> None:
    """Fail closed immediately if a CAPTCHA or anti-bot gate is encountered."""
    if _BOT_CHECK_RE.search(html_text):
        raise BotCheckError(
            "Authentication page contains a CAPTCHA or anti-bot verification gate.",
            hint="Automated bypass is disabled by policy. Authenticate manually in a browser.",
        )


def _extract_sesskey_and_userid(html_text: str) -> tuple[str | None, int | None]:
    sk_match = _SESSKEY_RE.search(html_text)
    sesskey = sk_match.group(1) if sk_match else None
    userid: int | None = None
    for pat in _USERID_PATTERNS:
        m = pat.search(html_text)
        if m:
            uid = int(m.group(1))
            if uid > 1:  # uid=0/1 are guest/not-logged-in in Moodle
                userid = uid
                break
    return sesskey, userid


def _is_login_page(url: str, html_text: str) -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    if any(hint in path for hint in _LOGIN_PATH_HINTS):
        return True
    return "loginformunivesp" in html_text or 'id="login-form"' in html_text


class AvaTransport:
    """High-level authenticated transport for AVA UNIVESP with transparent session management."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: SafeHttpClient | None = None,
        session_store: EncryptedSessionStore | None = None,
        credential_store: CredentialStore | None = None,
        redacting_filter: RedactingFilter | None = None,
    ) -> None:
        self.settings = settings
        self._owns_http = http_client is None
        self.http = http_client or SafeHttpClient(settings)
        self.session_store = session_store or EncryptedSessionStore(settings)
        self.credential_store = credential_store or CredentialStore()
        self.redacting_filter = redacting_filter
        self._session: CachedSession | None = None

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def __enter__(self) -> AvaTransport:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def session(self) -> CachedSession | None:
        return self._session

    @property
    def userid(self) -> int:
        if self._session is None:
            raise AuthError("Not authenticated.")
        return self._session.userid

    @property
    def sesskey(self) -> str:
        if self._session is None:
            raise AuthError("Not authenticated.")
        return self._session.sesskey

    def load_cached_session(self) -> CachedSession | None:
        """Load decrypted session from disk into the HTTP cookie jar."""
        cached = self.session_store.load()
        if cached is None:
            return None
        self._session = cached
        self.http.load_cookies(cached.cookies)
        if self.redacting_filter is not None:
            self.redacting_filter.register_secret(cached.sesskey)
        return cached

    def login(
        self,
        credentials: Credentials | None = None,
        *,
        username: str | None = None,
        password_stdin: bool = False,
        interactive: bool = False,
        persist: bool = True,
    ) -> CachedSession:
        """Authenticate against AVA UNIVESP and optionally persist encrypted session."""
        creds = credentials or self.credential_store.resolve(
            username=username,
            password_stdin=password_stdin,
            interactive=interactive,
        )
        if self.redacting_filter is not None:
            self.redacting_filter.register_secret(creds.password.get_secret_value())

        route = detect_auth_route(creds.username)
        logger.debug("Authenticating user via route=%s (source=%s)", route.value, creds.source)

        self.http.clear_cookies()

        if route in {AuthRoute.MICROSOFT_SSO_ADMIN, AuthRoute.MICROSOFT_SSO_ACADEMIC}:
            raise AuthError(
                f"Domain for '{creds.username}' uses Microsoft SSO ({route.value}), "
                "which requires interactive browser OAuth.",
                hint=(
                    "Only @aluno.univesp.br (SAML) and CPF/external local accounts "
                    "support CLI login."
                ),
            )

        if route == AuthRoute.ALUNO_SAML:
            sesskey, userid = self._login_aluno_saml(creds)
        else:
            sesskey, userid = self._login_local(creds)

        if self.redacting_filter is not None:
            self.redacting_filter.register_secret(sesskey)

        now = time.time()
        cookies = self.http.export_cookies(allowed_domains=frozenset({"ava.univesp.br"}))
        session = CachedSession(
            userid=userid,
            username=creds.username,
            sesskey=sesskey,
            created_at=now,
            expires_at=now + self.settings.session_ttl_seconds,
            cookies=cookies,
        )
        self._session = session
        if persist:
            self.session_store.save(session)
        return session

    def _login_aluno_saml(self, creds: Credentials) -> tuple[str, int]:
        saml_start = (
            f"{self.settings.base_url}/custom/univesp_saml.php"
            "?wantsurl=https%3A%2F%2Fava.univesp.br%2Fmy%2F"
        )
        resp1 = self.http.request("GET", saml_start, url_validator=validate_auth_url)
        html1 = resp1.text
        _check_for_bot_gate(html1)

        soup1 = BeautifulSoup(html1, "lxml")
        form1 = soup1.find("form")
        if not isinstance(form1, Tag):
            sk, uid = _extract_sesskey_and_userid(html1)
            if sk and uid:
                return sk, uid
            raise AuthError("SimpleSAMLphp login form not found on IdP page.")

        form_data: dict[str, str] = {}
        for inp in form1.find_all("input"):
            if not isinstance(inp, Tag):
                continue
            name = inp.get("name")
            if isinstance(name, str) and name:
                val = inp.get("value")
                form_data[name] = str(val) if val is not None else ""

        form_data["username"] = creds.username
        form_data["password"] = creds.password.get_secret_value()

        action1 = str(form1.get("action") or "")
        post_url1 = urljoin(str(resp1.url), action1) if action1 else str(resp1.url)

        resp2 = self.http.request(
            "POST",
            post_url1,
            url_validator=validate_auth_url,
            data=form_data,
        )
        html2 = resp2.text
        _check_for_bot_gate(html2)

        soup2 = BeautifulSoup(html2, "lxml")
        saml_input = soup2.find("input", attrs={"name": "SAMLResponse"})
        if not isinstance(saml_input, Tag):
            err_box = soup2.find(class_=re.compile(r"error|alert-danger", re.IGNORECASE))
            err_msg = (
                err_box.get_text(" ", strip=True) if err_box else "Invalid username or password."
            )
            raise AuthError(
                f"UNIVESP SAML authentication rejected: {err_msg}",
                hint="Verify your @aluno.univesp.br email and password.",
            )

        saml_form = saml_input.find_parent("form")
        if not isinstance(saml_form, Tag) or not saml_form.get("action"):
            raise AuthError("Malformed SAML assertion response from IdP.")

        acs_url = urljoin(str(resp2.url), str(saml_form["action"]))
        saml_payload: dict[str, str] = {"SAMLResponse": str(saml_input.get("value") or "")}
        relay_input = saml_form.find("input", attrs={"name": "RelayState"})
        if isinstance(relay_input, Tag) and relay_input.get("value") is not None:
            saml_payload["RelayState"] = str(relay_input["value"])

        resp3 = self.http.request(
            "POST",
            acs_url,
            url_validator=validate_auth_url,
            data=saml_payload,
        )
        html3 = resp3.text
        if _is_login_page(str(resp3.url), html3):
            raise AuthError("SAML assertion accepted by IdP but AVA redirected back to login.")

        sk, uid = _extract_sesskey_and_userid(html3)
        if not sk or not uid:
            resp_my = self.http.request(
                "GET", f"{self.settings.base_url}/my/", url_validator=validate_ava_url
            )
            sk, uid = _extract_sesskey_and_userid(resp_my.text)
        if not sk or not uid:
            raise AuthError("Could not extract Moodle session key or user ID after SAML login.")
        return sk, uid

    def _login_local(self, creds: Credentials) -> tuple[str, int]:
        login_url = f"{self.settings.base_url}/custom/univesp_login.php"
        resp1 = self.http.request("GET", login_url, url_validator=validate_auth_url)
        html1 = resp1.text
        _check_for_bot_gate(html1)

        soup1 = BeautifulSoup(html1, "lxml")
        form1 = soup1.find("form", id="login-form") or soup1.find("form")
        if not isinstance(form1, Tag):
            raise AuthError("Login form not found on AVA UNIVESP login page.")

        form_data: dict[str, str] = {}
        for inp in form1.find_all("input"):
            if not isinstance(inp, Tag):
                continue
            name = inp.get("name")
            if isinstance(name, str) and name:
                val = inp.get("value")
                form_data[name] = str(val) if val is not None else ""

        form_data["username"] = creds.username
        form_data["password"] = creds.password.get_secret_value()

        action1 = str(form1.get("action") or "/login/index.php")
        post_url = urljoin(str(resp1.url), action1)

        resp2 = self.http.request(
            "POST",
            post_url,
            url_validator=validate_auth_url,
            data=form_data,
        )
        html2 = resp2.text
        _check_for_bot_gate(html2)

        if _is_login_page(str(resp2.url), html2):
            raise AuthError(
                "Local AVA login rejected.",
                hint="Check your CPF/email and password.",
            )

        sk, uid = _extract_sesskey_and_userid(html2)
        if not sk or not uid:
            raise AuthError("Could not extract Moodle session key or user ID after local login.")
        return sk, uid

    def ensure_authenticated(self, *, allow_auto_login: bool = True) -> CachedSession:
        """Ensure an active session exists, loading from encrypted cache or auto-logging in."""
        if self._session is not None and not self._session.is_expired():
            return self._session

        cached = self.load_cached_session()
        if cached is not None:
            return cached

        if allow_auto_login:
            return self.login(interactive=False, persist=True)

        raise AuthError(
            "No active AVA UNIVESP session.",
            hint="Run `univesp auth login` or set UNIVESP_USERNAME and UNIVESP_PASSWORD.",
        )

    def logout(self, *, clear_keyring: bool = False) -> None:
        """Invalidate local session cache (and optionally remote Moodle session & keyring)."""
        if self._session is not None:
            try:
                logout_url = (
                    f"{self.settings.base_url}/login/logout.php?sesskey={self._session.sesskey}"
                )
                self.http.request("GET", logout_url, url_validator=validate_auth_url)
            except Exception as exc:
                logger.debug("Best-effort remote logout failed: %s", exc)
        self._session = None
        self.http.clear_cookies()
        self.session_store.clear(remove_key=True)
        if clear_keyring:
            self.credential_store.delete_from_keyring()

    def _refresh_session(self) -> None:
        """Clear expired session and re-authenticate transparently once."""
        logger.debug("Session expired or rejected; attempting transparent re-authentication.")
        self._session = None
        self.session_store.clear(remove_key=False)
        self.login(interactive=False, persist=True)

    def _ava_url(self, path_or_url: str) -> str:
        if path_or_url.startswith("https://"):
            return validate_ava_url(path_or_url)
        return validate_ava_url(urljoin(f"{self.settings.base_url}/", path_or_url.lstrip("/")))

    def get_html(self, path_or_url: str, *, _retried: bool = False) -> tuple[str, str]:
        """Fetch an authenticated AVA HTML page, auto-reauthenticating once on session expiry."""
        self.ensure_authenticated()
        target_url = self._ava_url(path_or_url)

        try:
            resp = self.http.request("GET", target_url, url_validator=validate_auth_url)
        except NetworkError:
            raise

        final_url = str(resp.url)
        final_host = (urlparse(final_url).hostname or "").lower()
        body = resp.text

        if final_host not in AUTH_ALLOWED_HOSTS or _is_login_page(final_url, body):
            if not _retried:
                self._refresh_session()
                return self.get_html(path_or_url, _retried=True)
            raise SessionExpiredError("AVA UNIVESP session expired and re-authentication failed.")

        if resp.status_code >= 400:
            raise NetworkError(f"AVA returned HTTP {resp.status_code} for {target_url}")

        return final_url, body

    def ajax(
        self,
        methodname: str,
        args: dict[str, Any],
        *,
        _retried: bool = False,
    ) -> Any:
        """Call a Moodle AJAX web service method with typed error handling and auto-reauth."""
        session = self.ensure_authenticated()
        endpoint = (
            f"{self.settings.base_url}/lib/ajax/service.php"
            f"?sesskey={session.sesskey}&info={methodname}"
        )
        payload = [{"index": 0, "methodname": methodname, "args": args}]

        resp = self.http.request(
            "POST",
            endpoint,
            url_validator=validate_ava_url,
            json_body=payload,
            headers={"Content-Type": "application/json"},
        )

        if resp.status_code in {401, 403}:
            if not _retried:
                self._refresh_session()
                return self.ajax(methodname, args, _retried=True)
            raise SessionExpiredError("AVA AJAX call unauthorized after session refresh.")

        if resp.status_code >= 400:
            raise NetworkError(f"Moodle AJAX HTTP {resp.status_code} for {methodname}")

        try:
            decoded = resp.json()
        except ValueError as exc:
            # Moodle sometimes returns an HTML login page with 200 OK when session expired
            if not _retried and _is_login_page(str(resp.url), resp.text):
                self._refresh_session()
                return self.ajax(methodname, args, _retried=True)
            raise MoodleApiError(
                f"Non-JSON response from Moodle AJAX for {methodname}",
                method=methodname,
            ) from exc

        if isinstance(decoded, dict) and decoded.get("error"):
            err_code = str(decoded.get("errorcode") or "")
            if err_code in _SESSION_ERROR_CODES and not _retried:
                self._refresh_session()
                return self.ajax(methodname, args, _retried=True)
            raise MoodleApiError(
                str(decoded.get("error")),
                method=methodname,
                errorcode=err_code or None,
            )

        if isinstance(decoded, list) and decoded:
            entry = decoded[0]
            if isinstance(entry, dict) and entry.get("error"):
                exc_info = entry.get("exception") or {}
                err_code = str(exc_info.get("errorcode") or "")
                err_msg = str(exc_info.get("message") or entry.get("error") or "Unknown error")
                if err_code in _SESSION_ERROR_CODES and not _retried:
                    self._refresh_session()
                    return self.ajax(methodname, args, _retried=True)
                raise MoodleApiError(
                    f"Moodle API error ({err_code or 'error'}): {err_msg}",
                    method=methodname,
                    errorcode=err_code or None,
                )
            if isinstance(entry, dict) and "data" in entry:
                return entry["data"]

        return decoded

    def check_session_live(self) -> bool:
        """Verify whether the currently loaded session is actively accepted by ava.univesp.br."""
        if self._session is None and self.load_cached_session() is None:
            return False
        assert self._session is not None
        try:
            data = self.ajax(
                "core_user_get_users_by_field",
                {"field": "id", "values": [str(self._session.userid)]},
                _retried=True,  # Do NOT trigger auto-reauth during passive status check
            )
            return isinstance(data, list) and len(data) > 0
        except Exception:
            return False
