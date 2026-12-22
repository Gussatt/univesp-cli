"""SQLite read-through TTL cache for non-sensitive AVA academic metadata."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from univesp_cli.config import ensure_private_dir


@dataclass(frozen=True)
class CacheStats:
    """Summary statistics for the local SQLite cache."""

    path: Path
    exists: bool
    size_bytes: int
    total_entries: int
    active_entries: int
    expired_entries: int
    by_namespace: dict[str, int]


class LocalCache:
    """Thread-safe-ish single-user SQLite TTL cache with 0600 permissions."""

    def __init__(self, db_path: Path, *, enabled: bool = True) -> None:
        self.db_path = db_path
        self.enabled = enabled
        if self.enabled:
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        ensure_private_dir(self.db_path.parent)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        with contextlib.suppress(OSError):
            os.chmod(self.db_path, 0o600)
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    cache_key TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_namespace ON cache_entries(namespace)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_expires ON cache_entries(expires_at)"
            )

    def get(self, key: str) -> str | None:
        """Return cached JSON/text payload if present and unexpired, else None."""
        if not self.enabled or not self.db_path.exists():
            return None
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload, expires_at FROM cache_entries WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            payload, expires_at = str(row[0]), float(row[1])
            if now >= expires_at:
                conn.execute("DELETE FROM cache_entries WHERE cache_key = ?", (key,))
                return None
            return payload

    def set(self, key: str, namespace: str, payload: str, ttl_seconds: int) -> None:
        """Store payload with a positive TTL."""
        if not self.enabled or ttl_seconds <= 0:
            return
        now = time.time()
        expires_at = now + ttl_seconds
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cache_entries (cache_key, namespace, payload, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    namespace = excluded.namespace,
                    payload = excluded.payload,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (key, namespace, payload, now, expires_at),
            )

    def clear(self, *, namespace: str | None = None) -> int:
        """Delete all entries (or only those in ``namespace``). Returns deleted row count."""
        if not self.db_path.exists():
            return 0
        with self._connect() as conn:
            if namespace:
                cur = conn.execute("DELETE FROM cache_entries WHERE namespace = ?", (namespace,))
            else:
                cur = conn.execute("DELETE FROM cache_entries")
            deleted = cur.rowcount if cur.rowcount is not None else 0
        return max(0, deleted)

    def prune_expired(self) -> int:
        """Remove expired rows from disk."""
        if not self.db_path.exists():
            return 0
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM cache_entries WHERE expires_at <= ?", (now,))
            return max(0, cur.rowcount or 0)

    def stats(self) -> CacheStats:
        """Return cache footprint and entry counts."""
        if not self.db_path.exists():
            return CacheStats(
                path=self.db_path,
                exists=False,
                size_bytes=0,
                total_entries=0,
                active_entries=0,
                expired_entries=0,
                by_namespace={},
            )
        now = time.time()
        size_bytes = self.db_path.stat().st_size
        with self._connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0])
            active = int(
                conn.execute(
                    "SELECT COUNT(*) FROM cache_entries WHERE expires_at > ?", (now,)
                ).fetchone()[0]
            )
            ns_rows = conn.execute(
                "SELECT namespace, COUNT(*) FROM cache_entries "
                "WHERE expires_at > ? GROUP BY namespace",
                (now,),
            ).fetchall()
            by_ns = {str(r[0]): int(r[1]) for r in ns_rows}
        return CacheStats(
            path=self.db_path,
            exists=True,
            size_bytes=size_bytes,
            total_entries=total,
            active_entries=active,
            expired_entries=max(0, total - active),
            by_namespace=by_ns,
        )
