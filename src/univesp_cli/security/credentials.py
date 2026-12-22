"""Secure multi-tier credential management (OS Keyring -> Env vars -> Interactive prompt)."""

from __future__ import annotations

import getpass
import logging
import os
import sys
from dataclasses import dataclass

from univesp_cli.exceptions import AuthError

logger = logging.getLogger(__name__)

KEYRING_SERVICE = "univesp-cli"
KEYRING_USERNAME_KEY = "__default_username__"


class SecretStr:
    """String wrapper whose repr/str never reveals the underlying secret."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __len__(self) -> int:
        return len(self._value)

    def __repr__(self) -> str:
        return "SecretStr('**********')"

    def __str__(self) -> str:
        return "**********"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretStr):
            return self._value == other._value
        return False


@dataclass(frozen=True)
class Credentials:
    """Pair of UNIVESP username (email or CPF) and masked password."""

    username: str
    password: SecretStr
    source: str = "env"  # keyring | env | prompt | stdin


def _get_keyring_backend() -> object | None:
    """Return usable keyring module or None if running in headless environment without backend."""
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring

        backend = keyring.get_keyring()
        if isinstance(backend, FailKeyring):
            return None
        # Null keyring also cannot persist secrets
        if type(backend).__name__.lower().startswith("null"):
            return None
        return keyring
    except Exception:
        return None


class CredentialStore:
    """Resolves and optionally persists credentials via OS Keyring without plaintext files."""

    def __init__(self, *, service_name: str = KEYRING_SERVICE) -> None:
        self.service_name = service_name

    def keyring_available(self) -> bool:
        """Return True if a real OS keyring backend is usable."""
        return _get_keyring_backend() is not None

    def save_to_keyring(self, username: str, password: str) -> bool:
        """Store username and password in OS Keyring. Returns False if keyring unavailable."""
        kr = _get_keyring_backend()
        if kr is None:
            return False
        try:
            kr.set_password(self.service_name, KEYRING_USERNAME_KEY, username)  # type: ignore[attr-defined]
            kr.set_password(self.service_name, username, password)  # type: ignore[attr-defined]
            return True
        except Exception as exc:
            logger.debug("OS keyring save unavailable: %s", exc)
            return False

    def load_from_keyring(self, username: str | None = None) -> Credentials | None:
        """Load credentials from OS Keyring if present."""
        kr = _get_keyring_backend()
        if kr is None:
            return None
        try:
            user = username or kr.get_password(self.service_name, KEYRING_USERNAME_KEY)  # type: ignore[attr-defined]
            if not user:
                return None
            pwd = kr.get_password(self.service_name, user)  # type: ignore[attr-defined]
            if not pwd:
                return None
            return Credentials(username=user.strip(), password=SecretStr(pwd), source="keyring")
        except Exception as exc:
            logger.debug("OS keyring load failed: %s", exc)
            return None

    def delete_from_keyring(self, username: str | None = None) -> bool:
        """Remove stored credentials from OS Keyring."""
        kr = _get_keyring_backend()
        if kr is None:
            return False
        removed = False
        try:
            user = username or kr.get_password(self.service_name, KEYRING_USERNAME_KEY)  # type: ignore[attr-defined]
            if user:
                try:
                    kr.delete_password(self.service_name, user)  # type: ignore[attr-defined]
                    removed = True
                except Exception as exc:
                    logger.debug("Keyring entry for user not present: %s", exc)
            try:
                kr.delete_password(self.service_name, KEYRING_USERNAME_KEY)  # type: ignore[attr-defined]
                removed = True
            except Exception as exc:
                logger.debug("Keyring default username entry not present: %s", exc)
        except Exception as exc:
            logger.debug("OS keyring delete failed: %s", exc)
        return removed

    def resolve(
        self,
        *,
        username: str | None = None,
        password_stdin: bool = False,
        interactive: bool = True,
    ) -> Credentials:
        """Resolve credentials in priority order: stdin -> env -> keyring -> interactive prompt.

        Never accepts plaintext password CLI flags to prevent shell history and `ps` exposure.
        """
        resolved_user = (username or os.environ.get("UNIVESP_USERNAME", "")).strip()

        if password_stdin:
            pwd_line = sys.stdin.readline().rstrip("\r\n")
            if not resolved_user:
                raise AuthError(
                    "Username required when using --password-stdin.",
                    hint="Pass --username <email-or-cpf> or set UNIVESP_USERNAME.",
                )
            if not pwd_line:
                raise AuthError("Empty password received on stdin.")
            return Credentials(username=resolved_user, password=SecretStr(pwd_line), source="stdin")

        env_pwd = os.environ.get("UNIVESP_PASSWORD", "")
        if resolved_user and env_pwd:
            return Credentials(username=resolved_user, password=SecretStr(env_pwd), source="env")

        kr_creds = self.load_from_keyring(resolved_user or None)
        if kr_creds is not None:
            return kr_creds

        if interactive and sys.stdin.isatty():
            if not resolved_user:
                resolved_user = input("UNIVESP e-mail ou CPF: ").strip()
            if not resolved_user:
                raise AuthError("Username cannot be empty.")
            pwd = getpass.getpass("UNIVESP senha: ")
            if not pwd:
                raise AuthError("Password cannot be empty.")
            return Credentials(username=resolved_user, password=SecretStr(pwd), source="prompt")

        raise AuthError(
            "UNIVESP credentials not found.",
            hint=(
                "Run `univesp auth login` interactively, store credentials in OS keyring, "
                "or set UNIVESP_USERNAME and UNIVESP_PASSWORD environment variables."
            ),
        )
