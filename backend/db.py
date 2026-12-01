"""Optional Postgres connections and ordered SQL migrations; no ORM.

psycopg is imported only when a pool is first built (get_pool), never at module import:
main.py imports this module on every startup, and a files-only install (DATABASE_URL
unset) must boot without the driver installed at all."""
from __future__ import annotations

import hashlib
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:   # annotations only; nothing is imported at runtime
    from psycopg_pool import ConnectionPool

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_GUARD = threading.Lock()
_POOL: ConnectionPool | None = None
_LOCAL = threading.local()


def enabled() -> bool:
    return bool(os.getenv("DATABASE_URL", "").strip())


def get_pool() -> ConnectionPool:
    global _POOL
    if not enabled():
        raise RuntimeError("Postgres is disabled: DATABASE_URL is unset")
    with _GUARD:
        if _POOL is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(os.environ["DATABASE_URL"].strip(), min_size=1, max_size=10,
                                  timeout=10, open=False,
                                  kwargs={"row_factory": dict_row, "autocommit": True,
                                          "application_name": "opentakeoff"})
            try:
                pool.open(wait=True, timeout=10)
            except Exception:
                pool.close()
                raise
            _POOL = pool
        return _POOL


def close() -> None:
    global _POOL
    with _GUARD:
        if _POOL is not None:
            _POOL.close()
            _POOL = None


@contextmanager
def transaction():
    """Commit on success, roll back on failure; nested callers use savepoints."""
    existing = getattr(_LOCAL, "connection", None)
    if existing is not None:
        previous = dict(_LOCAL.callbacks)
        try:
            with existing.transaction():
                yield existing
        except BaseException:
            _LOCAL.callbacks.clear()
            _LOCAL.callbacks.update(previous)
            raise
        return
    with get_pool().connection() as connection:
        _LOCAL.connection = connection
        _LOCAL.callbacks = {}
        try:
            with connection.transaction():
                yield connection
            callbacks = list(_LOCAL.callbacks.values())
        finally:
            del _LOCAL.connection
            del _LOCAL.callbacks
    for callback in callbacks:
        callback()


def after_commit(key, callback) -> None:
    """Coalesce side effects; a rolled-back savepoint cannot publish them."""
    callbacks = getattr(_LOCAL, "callbacks", None)
    if callbacks is None:
        callback()
    else:
        callbacks[key] = callback


@contextmanager
def read_connection():
    """Reuse the enclosing transaction without creating savepoints for reads."""
    existing = getattr(_LOCAL, "connection", None)
    if existing is not None:
        yield existing
    else:
        with get_pool().connection() as connection:
            yield connection


def migrate(directory: Path | None = None) -> list[str]:
    """Apply a checked migration set atomically, serialized across processes."""
    if not enabled():
        return []
    root = directory or MIGRATIONS_DIR
    files = sorted(root.glob("*.sql"))
    numbers = set()
    migrations = []
    for path in files:
        match = re.fullmatch(r"(\d{4})_[a-z0-9_]+\.sql", path.name)
        if not match or match[1] in numbers:
            raise RuntimeError(f"Invalid or duplicate migration number: {path.name}")
        numbers.add(match[1])
        source = path.read_text()
        migrations.append((path.name, source, hashlib.sha256(source.encode()).hexdigest()))
    applied = []
    with transaction() as connection:
        connection.execute("select pg_advisory_xact_lock(hashtextextended('otp_schema_migrations', 0))")
        connection.execute("""create table if not exists schema_migrations (
            name text primary key, checksum text not null,
            applied_at timestamptz not null default now()
        )""")
        existing = {row["name"]: row["checksum"] for row in connection.execute("select name, checksum from schema_migrations")}
        for name, source, checksum in migrations:
            if name in existing:
                if existing[name] != checksum:
                    raise RuntimeError(f"Previously applied migration changed: {name}")
                continue
            connection.execute(source, prepare=False)
            connection.execute("insert into schema_migrations (name, checksum) values (%s, %s)", (name, checksum))
            applied.append(name)
    return applied
