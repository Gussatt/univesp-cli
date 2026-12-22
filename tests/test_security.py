"""Security tests: URL/SSRF guard, path traversal, session encryption, perms, redaction, credentials."""

from __future__ import annotations

import logging
import os
import stat
import time
from pathlib import Path

import pytest

from univesp_cli.config import Settings
from univesp_cli.exceptions import AuthError, SecurityError
from univesp_cli.security.credentials import CredentialStore, SecretStr
from univesp_cli.security.redaction import RedactingFilter, redact_text
from univesp_cli.security.session_store import CachedCookie, CachedSession, EncryptedSessionStore
from univesp_cli.security.url_guard import (
    resolve_safe_destination,
    sanitize_filename,
    validate_auth_url,
    validate_ava_url,
    validate_download_url,
)


class TestUrlGuard:
    def test_auth_url_allows_only_univesp_auth_hosts(self) -> None:
        assert validate_auth_url("https://ava.univesp.br/my/") == "https://ava.univesp.br/my/"
        assert (
            validate_auth_url("https://login.univesp.br/simplesaml/module.php")
            == "https://login.univesp.br/simplesaml/module.php"
        )

    @pytest.mark.parametrize(
        "bad_url",
        [
            "http://ava.univesp.br/my/",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@ava.univesp.br/my/",
            "https://evil.example.com/steal",
            "https://ava.univesp.br.evil.com/my/",
            "https://127.0.0.1/my/",
            "https://169.254.169.254/latest/meta-data/",
            "https://[::1]/",
            "https://localhost/my/",
            "https://service.internal/my/",
            "https://assets.univesp.br/foo.pdf",
        ],
    )
    def test_auth_url_blocks_untrusted_or_unsafe_urls(self, bad_url: str) -> None:
        with pytest.raises(SecurityError):
            validate_auth_url(bad_url)

    def test_ava_url_strictly_pins_ava_host(self) -> None:
        assert validate_ava_url("https://ava.univesp.br/lib/ajax/service.php")
        with pytest.raises(SecurityError):
            validate_ava_url("https://login.univesp.br/")

    def test_download_url_cookie_isolation(self) -> None:
        url, send_cookies = validate_download_url(
            "https://ava.univesp.br/admin/tool/certificate/view.php?code=ABC"
        )
        assert url.startswith("https://ava.univesp.br/")
        assert send_cookies is True

        url2, send_cookies2 = validate_download_url(
            "https://assets.univesp.br/disciplinas/dpa/pdf/slides.pdf"
        )
        assert url2.endswith("slides.pdf")
        assert send_cookies2 is False

        with pytest.raises(SecurityError):
            validate_download_url("https://cdn.external.org/book.pdf", allow_external=False)

        url3, send_cookies3 = validate_download_url(
            "https://cdn.external.org/book.pdf", allow_external=True
        )
        assert url3 == "https://cdn.external.org/book.pdf"
        assert send_cookies3 is False

    def test_filename_sanitization_and_traversal_prevention(self, tmp_path: Path) -> None:
        assert sanitize_filename("../../etc/passwd") == "passwd"
        assert sanitize_filename("..\\..\\windows\\system32\\cmd.exe") == "cmd.exe"
        assert sanitize_filename("   ...  ") == "download"
        assert sanitize_filename("Aula 07 — Inclusão & Acessibilidade!.pdf") == (
            "Aula 07 Inclusao _ Acessibilidade_.pdf"
        )

        dest = resolve_safe_destination(tmp_path, "../../etc/shadow")
        assert dest.parent == tmp_path.resolve()
        assert dest.name == "shadow"


class TestEncryptedSessionStore:
    def test_roundtrip_encryption_and_strict_permissions(self, tmp_settings: Settings) -> None:
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        session = CachedSession(
            userid=10001,
            username="20000001@aluno.univesp.br",
            sesskey="SUPER_SECRET_SESSKEY_123",
            expires_at=time.time() + 3600,
            cookies=[
                CachedCookie(
                    name="MoodleSession",
                    value="TOP_SECRET_COOKIE_VALUE",
                    domain="ava.univesp.br",
                )
            ],
        )
        store.save(session)

        raw_disk = tmp_settings.session_file.read_bytes()
        assert b"SUPER_SECRET_SESSKEY_123" not in raw_disk
        assert b"TOP_SECRET_COOKIE_VALUE" not in raw_disk

        # Check strict 0600 file permissions and 0700 directory permissions
        assert stat.S_IMODE(os.stat(tmp_settings.session_file).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(tmp_settings.key_file).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(tmp_settings.state_dir).st_mode) == 0o700

        loaded = store.load()
        assert loaded is not None
        assert loaded.userid == 10001
        assert loaded.sesskey == "SUPER_SECRET_SESSKEY_123"
        assert loaded.cookies[0].value == "TOP_SECRET_COOKIE_VALUE"

    def test_tampered_ciphertext_invalidates_cleanly(self, tmp_settings: Settings) -> None:
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        store.save(
            CachedSession(
                userid=1,
                username="test@aluno.univesp.br",
                sesskey="abc",
                expires_at=time.time() + 3600,
            )
        )
        # Corrupt ciphertext
        tmp_settings.session_file.write_bytes(b"tampered-bytes")
        assert store.load() is None
        assert not tmp_settings.session_file.exists()

    def test_expired_session_is_discarded(self, tmp_settings: Settings) -> None:
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        store.save(
            CachedSession(
                userid=1,
                username="test@aluno.univesp.br",
                sesskey="abc",
                expires_at=time.time() - 10,
            )
        )
        assert store.load() is None

    def test_clear_removes_session_and_key(self, tmp_settings: Settings) -> None:
        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        store.save(
            CachedSession(
                userid=1,
                username="test@aluno.univesp.br",
                sesskey="abc",
                expires_at=time.time() + 3600,
            )
        )
        assert store.clear(remove_key=True) is True
        assert not tmp_settings.session_file.exists()
        assert not tmp_settings.key_file.exists()


class TestRedactionAndCredentials:
    def test_redact_text_scrubs_tokens_and_secrets(self) -> None:
        raw = (
            "POST /lib/ajax/service.php?sesskey=AbCdEf1234 "
            "Cookie: MoodleSession=xyz999; SimpleSAMLAuthToken=tok777 "
            "Authorization: Bearer my-bearer-token "
            "password=MyRealPassword123"
        )
        cleaned = redact_text(raw, extra_secrets=("MyRealPassword123",))
        assert "AbCdEf1234" not in cleaned
        assert "xyz999" not in cleaned
        assert "tok777" not in cleaned
        assert "my-bearer-token" not in cleaned
        assert "MyRealPassword123" not in cleaned
        assert "[REDACTED]" in cleaned

    def test_redacting_filter_scrubs_log_records(self) -> None:
        flt = RedactingFilter()
        flt.register_secret("SecretPass99")
        record = logging.LogRecord(
            name="test",
            level=logging.DEBUG,
            pathname="",
            lineno=0,
            msg="Using password=%s and sesskey=abc123",
            args=("SecretPass99",),
            exc_info=None,
        )
        assert flt.filter(record) is True
        formatted = record.getMessage()
        assert "SecretPass99" not in formatted
        assert "abc123" not in formatted

    def test_secret_str_never_reveals_in_repr(self) -> None:
        sec = SecretStr("top-secret-password")
        assert "top-secret-password" not in repr(sec)
        assert "top-secret-password" not in str(sec)
        assert sec.get_secret_value() == "top-secret-password"

    def test_credential_store_env_and_missing_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("UNIVESP_USERNAME", "12345@aluno.univesp.br")
        monkeypatch.setenv("UNIVESP_PASSWORD", "test-pass")
        store = CredentialStore()
        creds = store.resolve(interactive=False)
        assert creds.username == "12345@aluno.univesp.br"
        assert creds.password.get_secret_value() == "test-pass"
        assert creds.source == "env"

        monkeypatch.delenv("UNIVESP_USERNAME")
        monkeypatch.delenv("UNIVESP_PASSWORD")
        monkeypatch.setattr(store, "load_from_keyring", lambda _u=None: None)
        with pytest.raises(AuthError):
            store.resolve(interactive=False)
