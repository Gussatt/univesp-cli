"""Authenticated-encryption persistent session storage (Fernet AES+HMAC, 0600 atomic writes)."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field

from univesp_cli.config import Settings, ensure_private_dir
from univesp_cli.security.credentials import KEYRING_SERVICE, _get_keyring_backend

logger = logging.getLogger(__name__)

_KEYRING_SESSION_KEY_NAME = "__session_fernet_key__"


class CachedCookie(BaseModel):
    """Serializable HTTP cookie restricted to allowlisted domains."""

    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = True
    expires: int | None = None


class CachedSession(BaseModel):
    """Authenticated AVA Moodle session snapshot persisted encrypted on disk."""

    userid: int
    username: str
    sesskey: str
    created_at: float = Field(default_factory=time.time)
    expires_at: float
    cookies: list[CachedCookie] = Field(default_factory=list)

    def is_expired(self, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        return current >= self.expires_at


def _atomic_write_private(path: Path, data: bytes) -> None:
    """Atomically write bytes to path with strict 0600 owner-only permissions."""
    ensure_private_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


class EncryptedSessionStore:
    """Persists AVA session cookies & sesskey encrypted at rest using Fernet."""

    def __init__(self, settings: Settings, *, use_keyring_for_key: bool = True) -> None:
        self.settings = settings
        self._use_keyring_for_key = use_keyring_for_key

    def _get_or_create_key(self) -> bytes:
        # Prefer OS Keyring for the Fernet master key when available
        if self._use_keyring_for_key:
            kr = _get_keyring_backend()
            if kr is not None:
                try:
                    existing = kr.get_password(KEYRING_SERVICE, _KEYRING_SESSION_KEY_NAME)  # type: ignore[attr-defined]
                    if isinstance(existing, str) and existing:
                        return existing.encode("ascii")
                    new_key = Fernet.generate_key()
                    kr.set_password(  # type: ignore[attr-defined]
                        KEYRING_SERVICE, _KEYRING_SESSION_KEY_NAME, new_key.decode("ascii")
                    )
                    return new_key
                except Exception as exc:
                    logger.debug(
                        "Keyring unavailable for session key; falling back to 0600 file: %s", exc
                    )

        key_path = self.settings.key_file
        if key_path.exists():
            with contextlib.suppress(OSError):
                os.chmod(key_path, 0o600)
            return key_path.read_bytes().strip()

        new_key = Fernet.generate_key()
        _atomic_write_private(key_path, new_key)
        return new_key

    def _load_existing_key(self) -> bytes | None:
        if self._use_keyring_for_key:
            kr = _get_keyring_backend()
            if kr is not None:
                try:
                    existing = kr.get_password(KEYRING_SERVICE, _KEYRING_SESSION_KEY_NAME)  # type: ignore[attr-defined]
                    if isinstance(existing, str) and existing:
                        return existing.encode("ascii")
                except Exception as exc:
                    logger.debug("Keyring read failed during key lookup: %s", exc)
        key_path = self.settings.key_file
        if key_path.exists():
            return key_path.read_bytes().strip()
        return None

    def save(self, session: CachedSession) -> None:
        """Encrypt and atomically persist the session snapshot."""
        key = self._get_or_create_key()
        fernet = Fernet(key)
        plaintext = session.model_dump_json().encode("utf-8")
        token = fernet.encrypt(plaintext)
        _atomic_write_private(self.settings.session_file, token)

    def load(self) -> CachedSession | None:
        """Load and decrypt cached session if present, valid, and not expired."""
        session_path = self.settings.session_file
        if not session_path.exists():
            return None

        key = self._load_existing_key()
        if not key:
            logger.debug("Session file exists without decryption key; discarding.")
            self.clear(remove_key=False)
            return None

        try:
            fernet = Fernet(key)
            token = session_path.read_bytes().strip()
            # Also enforce TTL via Fernet's authenticated timestamp
            ttl = max(60, self.settings.session_ttl_seconds)
            plaintext = fernet.decrypt(token, ttl=ttl)
            session = CachedSession.model_validate_json(plaintext)
        except (InvalidToken, ValueError, OSError) as exc:
            logger.debug("Cached session invalid or expired (%s); clearing.", type(exc).__name__)
            self.clear(remove_key=False)
            return None

        if session.is_expired():
            logger.debug("Cached session past expires_at; clearing.")
            self.clear(remove_key=False)
            return None

        return session

    def clear(self, *, remove_key: bool = False) -> bool:
        """Remove persisted session ciphertext (and optionally the encryption key)."""
        removed = False
        if self.settings.session_file.exists():
            self.settings.session_file.unlink(missing_ok=True)
            removed = True
        if remove_key:
            if self.settings.key_file.exists():
                self.settings.key_file.unlink(missing_ok=True)
                removed = True
            if self._use_keyring_for_key:
                kr = _get_keyring_backend()
                if kr is not None:
                    try:
                        kr.delete_password(KEYRING_SERVICE, _KEYRING_SESSION_KEY_NAME)  # type: ignore[attr-defined]
                        removed = True
                    except Exception as exc:
                        logger.debug("Keyring delete ignored during session clear: %s", exc)
        return removed
