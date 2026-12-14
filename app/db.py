"""PostgreSQL connection pooling and transaction management using psycopg3."""
from __future__ import annotations

from contextlib import contextmanager
import threading
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool_lock = threading.Lock()
_pool: ConnectionPool | None = None


def open_pool() -> ConnectionPool:
    """Initialize and open the shared psycopg3 connection pool."""
    global _pool
    with _pool_lock:
        if _pool is not None and not _pool.closed:
            return _pool
        settings = get_settings()
        _pool = ConnectionPool(
            conninfo=settings.conninfo,
            min_size=settings.pool_min_size,
            max_size=settings.pool_max_size,
            kwargs={"row_factory": dict_row},
            open=False,
        )
        _pool.open(wait=True)
        return _pool


def close_pool() -> None:
    """Close the shared connection pool if it is open."""
    global _pool
    with _pool_lock:
        if _pool is not None and not _pool.closed:
            _pool.close()
        _pool = None


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yield a psycopg3 connection from the pool (or direct connect fallback)."""
    pool = _pool
    if pool is not None and not pool.closed:
        with pool.connection() as conn:
            yield conn
        return

    settings = get_settings()
    with psycopg.connect(settings.conninfo, row_factory=dict_row) as conn:
        yield conn


def check_database_health() -> bool:
    """Return True if PostgreSQL accepts a simple readiness query."""
    try:
        with get_connection() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)
    except Exception:
        return False
