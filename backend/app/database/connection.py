"""
PostgreSQL Connection and Connection Pool Management for AquaFoods.
Uses the official psycopg_pool.ConnectionPool for Psycopg 3 with close_returns=True.
Provides lazy, fork-safe initialization, automatic transaction rollback on connection return,
connection pool status reporting, and direct connection fallback for standalone scripts/migrations.
"""

import atexit
import importlib
import logging
import os
import threading
from typing import TYPE_CHECKING, Any, Dict, Optional, cast

if TYPE_CHECKING:
    from psycopg import Connection
    from psycopg.rows import DictRow
    from psycopg_pool import ConnectionPool

from .migrations import run_migrations
from .users import ensure_auth_schema

logger = logging.getLogger("aquafoods.database.connection")

# Global pool state (lazily initialized and fork-safe)
_pool: Optional["ConnectionPool[Connection[DictRow]]"] = None
_pool_pid: Optional[int] = None
_pool_lock = threading.Lock()


def _resolve_database_url(config: Optional[Dict[str, Any]] = None) -> str:
    """Resolve the PostgreSQL connection URL from config or environment."""
    database_url = None
    if isinstance(config, dict):
        database_url = config.get("DATABASE_URL")
    if not database_url:
        database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured in the .env file")
    return database_url


def _get_psycopg_modules():
    """Dynamically import psycopg and dict_row."""
    try:
        psycopg = importlib.import_module("psycopg")
        dict_row = importlib.import_module("psycopg.rows").dict_row
        return psycopg, dict_row
    except ImportError as error:
        raise RuntimeError(
            "PostgreSQL requires the psycopg[binary] package"
        ) from error


def get_pool(config: Optional[Dict[str, Any]] = None) -> "ConnectionPool[Connection[DictRow]]":
    """
    Get or lazily initialize the process-local psycopg_pool.ConnectionPool.
    Ensures fork-safety by checking os.getpid() so child worker processes
    (e.g., Gunicorn workers) do not share parent socket file descriptors.
    """
    global _pool, _pool_pid
    current_pid = os.getpid()

    # If the process has forked, discard inherited parent pool reference
    if _pool is not None and _pool_pid != current_pid:
        logger.info(
            "Detected process fork (parent PID: %s, current PID: %s); discarding inherited pool",
            _pool_pid,
            current_pid,
        )
        _pool = None
        _pool_pid = None

    if _pool is not None and not _pool.closed:
        return _pool

    with _pool_lock:
        # Re-check inside lock
        if _pool is not None and _pool_pid == current_pid and not _pool.closed:
            return _pool

        database_url = _resolve_database_url(config)
        _, dict_row = _get_psycopg_modules()

        try:
            from psycopg_pool import ConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "Connection pooling requires the psycopg_pool package. "
                "Install it with `pip install psycopg_pool`."
            ) from exc

        min_size = int(os.getenv("DB_POOL_MIN_SIZE", "2"))
        max_size = int(os.getenv("DB_POOL_MAX_SIZE", "10"))
        timeout = float(os.getenv("DB_POOL_TIMEOUT", "30.0"))

        logger.info(
            "Initializing PostgreSQL connection pool (PID: %s, min: %d, max: %d, timeout: %.1fs)",
            current_pid,
            min_size,
            max_size,
            timeout,
        )

        pool = cast(
            "ConnectionPool[Connection[DictRow]]",
            ConnectionPool(
                database_url,
                min_size=min_size,
                max_size=max_size,
                timeout=timeout,
                close_returns=True,
                kwargs={"row_factory": dict_row},
                open=True,
                name=f"aquafoods-pool-{current_pid}",
            ),
        )

        _pool = pool
        _pool_pid = current_pid
        return pool


def connect(
    config: Optional[Dict[str, Any]] = None,
    direct: bool = False,
    timeout: Optional[float] = None,
) -> "Connection[DictRow]":
    """
    Acquire a connection from the centralized PostgreSQL pool.
    With close_returns=True, calling conn.close() safely returns the connection
    to the pool and rolls back any uncommitted transactions automatically.

    If direct=True, opens an unpooled standalone connection.
    If timeout is specified, overrides the default pool acquisition timeout (seconds).
    """
    if direct:
        return connect_direct(config)

    pool = get_pool(config)
    return pool.getconn(timeout=timeout)


def connect_direct(config: Optional[Dict[str, Any]] = None) -> "Connection[DictRow]":
    """
    Open a direct, unpooled PostgreSQL connection.
    Use for migrations, database setup, or standalone scripts that require
    a dedicated, non-pooled socket.
    """
    database_url = _resolve_database_url(config)
    psycopg, dict_row = _get_psycopg_modules()

    return cast(
        "Connection[DictRow]",
        psycopg.connect(
            database_url,
            row_factory=dict_row,
        ),
    )


def close_pool() -> None:
    """
    Cleanly shut down the process-local connection pool.
    Closes all idle and active connections.
    """
    global _pool, _pool_pid
    with _pool_lock:
        if _pool is not None and not _pool.closed:
            logger.info("Closing PostgreSQL connection pool (PID: %s)", _pool_pid)
            try:
                _pool.close()
            except Exception as exc:
                logger.warning("Error during pool closure: %s", exc)
        _pool = None
        _pool_pid = None


atexit.register(close_pool)


def get_pool_status() -> Dict[str, Any]:
    """
    Return non-sensitive status metrics for the connection pool.
    Useful for health checks and internal monitoring.
    """
    global _pool
    if _pool is None or _pool.closed:
        return {
            "active": False,
            "pool_size": 0,
            "pool_available": 0,
            "requests_waiting": 0,
        }

    stats = _pool.get_stats()
    return {
        "active": True,
        "min_size": _pool.min_size,
        "max_size": _pool.max_size,
        "pool_size": stats.get("pool_size", 0),
        "pool_available": stats.get("pool_available", 0),
        "requests_waiting": stats.get("requests_waiting", 0),
    }


def ensure_schema(connection):
    """Ensure the PostgreSQL database schema is up to date via versioned migrations."""
    ensure_auth_schema(connection)
    run_migrations(connection)

    try:
        from .quickbooks import migrate_unencrypted_tokens
        migrate_unencrypted_tokens(connection)
        connection.commit()
    except Exception:
        connection.rollback()

    connection.commit()
