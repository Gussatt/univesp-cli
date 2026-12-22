"""Configuration and XDG-compliant directory management for univesp-cli."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from platformdirs import user_cache_dir, user_config_dir, user_state_dir

APP_NAME = "univesp-cli"
AVA_BASE_URL = "https://ava.univesp.br"
IDP_HOST = "login.univesp.br"
BRT_TZ = ZoneInfo("America/Sao_Paulo")

# Strict allowlists for security boundaries
AUTH_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "ava.univesp.br",
        "login.univesp.br",
    }
)

DOWNLOAD_ALLOWED_HOST_SUFFIXES: tuple[str, ...] = (".univesp.br",)

DOWNLOAD_ALLOWED_EXACT_HOSTS: frozenset[str] = frozenset(
    {
        "ava.univesp.br",
        "assets.univesp.br",
        "apps.univesp.br",
        "univesp.br",
    }
)

DEFAULT_CACHE_TTLS: dict[str, int] = {
    "user": 3600,
    "courses": 300,
    "course_state": 600,
    "grades_overview": 300,
    "course_grades": 300,
    "page_content": 1800,
    "forum_discussions": 180,
    "discussion_posts": 300,
    "deadlines": 180,
    "notifications": 120,
    "messages": 120,
    "quiz": 300,
    "certificate": 1800,
}


def ensure_private_dir(path: Path) -> Path:
    """Create directory if missing and enforce owner-only permissions (0700)."""
    import contextlib

    path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    return path


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw)
        return val if val >= 0 else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for univesp-cli."""

    base_url: str = AVA_BASE_URL
    state_dir: Path = field(default_factory=lambda: Path(user_state_dir(APP_NAME)))
    cache_dir: Path = field(default_factory=lambda: Path(user_cache_dir(APP_NAME)))
    config_dir: Path = field(default_factory=lambda: Path(user_config_dir(APP_NAME)))
    timeout_seconds: float = 25.0
    connect_timeout_seconds: float = 12.0
    max_retries: int = 3
    session_ttl_seconds: int = 12 * 3600
    max_download_bytes: int = 100 * 1024 * 1024  # 100 MiB
    use_cache: bool = True
    cache_ttls: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_CACHE_TTLS))
    user_agent: str = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 univesp-cli/0.1.0"
    )

    @property
    def session_file(self) -> Path:
        return self.state_dir / "session.enc"

    @property
    def key_file(self) -> Path:
        return self.state_dir / "session.key"

    @property
    def cache_db_file(self) -> Path:
        return self.cache_dir / "cache.sqlite3"

    def ensure_dirs(self) -> None:
        """Ensure state, cache, and config directories exist with 0700 perms."""
        ensure_private_dir(self.state_dir)
        ensure_private_dir(self.cache_dir)
        ensure_private_dir(self.config_dir)

    @classmethod
    def from_env(cls, *, use_cache: bool = True) -> Settings:
        """Build settings from environment variables with safe defaults."""
        state_override = os.environ.get("UNIVESP_STATE_DIR")
        cache_override = os.environ.get("UNIVESP_CACHE_DIR")
        config_override = os.environ.get("UNIVESP_CONFIG_DIR")
        no_cache_env = os.environ.get("UNIVESP_NO_CACHE", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        return cls(
            state_dir=Path(state_override) if state_override else Path(user_state_dir(APP_NAME)),
            cache_dir=Path(cache_override) if cache_override else Path(user_cache_dir(APP_NAME)),
            config_dir=(
                Path(config_override) if config_override else Path(user_config_dir(APP_NAME))
            ),
            timeout_seconds=_env_float("UNIVESP_TIMEOUT", 25.0),
            connect_timeout_seconds=_env_float("UNIVESP_CONNECT_TIMEOUT", 12.0),
            max_retries=_env_int("UNIVESP_MAX_RETRIES", 3),
            session_ttl_seconds=_env_int("UNIVESP_SESSION_TTL", 12 * 3600),
            max_download_bytes=_env_int("UNIVESP_MAX_DOWNLOAD_BYTES", 100 * 1024 * 1024),
            use_cache=use_cache and not no_cache_env,
        )
