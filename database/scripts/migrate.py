#!/usr/bin/env python3
"""
Standalone PostgreSQL Migration Runner for AquaFoods.
==============================================================================
Executes database migrations and token encryption in complete isolation from
the Flask web application, Waitress server, and background QBO worker.

USAGE:
------------------------------------------------------------------------------
python database/scripts/migrate.py --target-db <DB> --expected-host <HOST> --expected-port <PORT>

Examples:
  python database/scripts/migrate.py --target-db aquafoods --expected-host 127.0.0.1 --expected-port 5432
  python database/scripts/migrate.py --target-db aquafoods_recovery_rehearsal --expected-host db.internal --expected-port 5432

MANDATORY TARGET VERIFICATION:
------------------------------------------------------------------------------
The --target-db, --expected-host, and --expected-port arguments are strictly
required. Before executing any schema changes or migrations, this runner queries
PostgreSQL:
  SELECT current_database(), current_user, inet_server_addr(), inet_server_port();
and enforces exact matches against --target-db, --expected-host, and --expected-port.
If any target parameter does not match:
  - Logs a critical error.
  - Closes the connection safely.
  - Exits with a non-zero exit code (sys.exit(1)).
  - Does NOT execute ensure_auth_schema(), run_migrations(), or
    migrate_unencrypted_tokens().
Never logs passwords, tokens, credentials, or full DATABASE_URL strings.

ARCHITECTURAL LOCK & EXECUTION SEQUENCE:
------------------------------------------------------------------------------
This script coordinates discrete operations with distinct transaction and
locking boundaries:
1. Target Database Identity Verification
   - Queries current_database(), current_user, inet_server_addr(), inet_server_port().
   - Exact comparison against --target-db. Fails closed before any DDL.
2. Phase 1: Auth Schema Initialization (ensure_auth_schema)
   - Executes DDL (CREATE TABLE IF NOT EXISTS users, password_reset_tokens).
   - Runs in the connection's initial transaction; unadvisory-locked.
   - Commits prior to migration execution.
3. Phase 2: Versioned Sequential Migrations (run_migrations)
   - Acquires PostgreSQL transaction-scoped advisory lock 728491035:
     SELECT pg_advisory_xact_lock(728491035).
   - Sequentially applies pending SQL migration files (001 through 005)
     and records applied versions into schema_migrations.
   - Commits internally, which ATOMICALLY RELEASES advisory lock 728491035.
4. Phase 3: QuickBooks Token Encryption Migration (migrate_unencrypted_tokens)
   - Executes in a separate post-migration transaction AFTER advisory lock
     728491035 has already been released.
   - Scans quickbooks_tokens and encrypts any plaintext tokens with Fernet.
   - Fails closed: on any token migration exception, the transaction is
     rolled back and the process exits with a non-zero exit code (sys.exit(1)).

SIDE-EFFECT ISOLATION:
------------------------------------------------------------------------------
Uses importlib.util to load backend/app/database/ modules by file location.
This bypasses backend/app/__init__.py entirely, preventing unintended import
of backend/app/api/routes.py, Flask initialization, or startup table queries.
(Note: Standalone execution does not alter existing runtime startup behavior
in routes.py when the web application itself is started).
==============================================================================
"""

import argparse
import importlib.util
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("aquafoods.migrate")

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / "backend" / ".env")


def _load_isolated_module(module_name: str, rel_path: str):
    """
    Load a module by file location in complete isolation without triggering
    parent package __init__.py execution.
    """
    target_path = REPO_ROOT / rel_path
    if not target_path.is_file():
        raise FileNotFoundError(f"Target module file not found: {target_path}")

    spec = importlib.util.spec_from_file_location(module_name, target_path)
    if not spec or not spec.loader:
        raise ImportError(f"Cannot load module spec for {target_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse and validate command line arguments."""
    parser = argparse.ArgumentParser(
        description="AquaFoods Standalone PostgreSQL Migration Runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Mandatory Target Verification:
  You must explicitly specify the expected target database name, host, and port.
  The runner queries PostgreSQL for connection identity immediately upon connection
  and aborts without executing DDL if there is any mismatch.

Examples:
  python database/scripts/migrate.py --target-db aquafoods --expected-host 127.0.0.1 --expected-port 5432
  python database/scripts/migrate.py --target-db aquafoods_recovery_rehearsal --expected-host db.internal --expected-port 5432
""",
    )
    parser.add_argument(
        "--target-db",
        required=True,
        dest="target_db",
        help="Mandatory expected PostgreSQL database name. Execution aborts if the connection targets any other database.",
    )
    parser.add_argument(
        "--expected-host",
        required=True,
        dest="expected_host",
        help="Mandatory expected PostgreSQL host name or IP address (e.g. 127.0.0.1, localhost, or db.internal).",
    )
    parser.add_argument(
        "--expected-port",
        required=True,
        dest="expected_port",
        type=int,
        help="Mandatory expected PostgreSQL port (e.g. 5432).",
    )
    return parser.parse_args(argv)


def run_standalone_migrations(
    argv: Optional[List[str]] = None,
    target_db: Optional[str] = None,
    expected_host: Optional[str] = None,
    expected_port: Optional[int] = None,
) -> None:
    """
    Execute standalone migration lifecycle.
    Enforces target database, host, and port verification before any DDL or migration functions are called.
    Fails closed (exit code 1) on any failure or mismatch.
    """
    # 1. Target database argument verification (fails before opening any connection)
    if target_db is None or expected_host is None or expected_port is None:
        try:
            args = parse_args(argv)
            target_db = target_db or args.target_db
            expected_host = expected_host or args.expected_host
            expected_port = expected_port or args.expected_port
        except SystemExit as exc:
            # Re-raise standard argparse exit (code 2 on missing/invalid arguments)
            raise exc

    if not target_db or not str(target_db).strip():
        logger.critical("Mandatory --target-db parameter is missing or empty. Aborting before connection.")
        sys.exit(1)

    if not expected_host or not str(expected_host).strip():
        logger.critical("Mandatory --expected-host parameter is missing or empty. Aborting before connection.")
        sys.exit(1)

    if not expected_port or int(expected_port) <= 0:
        logger.critical("Mandatory --expected-port parameter is invalid or missing. Aborting before connection.")
        sys.exit(1)

    database_url = os.getenv("DATABASE_URL")
    if not database_url or not database_url.strip():
        logger.critical("DATABASE_URL is not configured in the environment.")
        sys.exit(1)

    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        logger.critical("PostgreSQL driver psycopg[binary] is required: %s", exc)
        sys.exit(1)

    # 2. Load database modules via isolated loader (no app/__init__.py or routes.py side effects)
    logger.info("Loading migration modules in isolated context...")
    try:
        users_mod = _load_isolated_module("users_isolated", "backend/app/database/users.py")
        mig_mod = _load_isolated_module("migrations_isolated", "backend/app/database/migrations.py")
        qbo_mod = _load_isolated_module("quickbooks_isolated", "backend/app/database/quickbooks.py")
    except Exception as exc:
        logger.critical("Failed to load isolated migration modules: %s", exc)
        sys.exit(1)

    logger.info("Connecting to PostgreSQL for out-of-band migration execution...")
    try:
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            # 3. Read-only database identity query
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT current_database(), current_user, inet_server_addr()::text, inet_server_port();"
                )
                identity = cur.fetchone()

            if not identity:
                logger.critical("Failed to retrieve database connection identity from server.")
                sys.exit(1)

            if isinstance(identity, dict):
                actual_db = identity.get("current_database")
                actual_user = identity.get("current_user")
                server_addr = identity.get("inet_server_addr") or "local/socket"
                server_port = identity.get("inet_server_port") or "default"
            else:
                actual_db = identity[0]
                actual_user = identity[1]
                server_addr = str(identity[2]) if len(identity) > 2 and identity[2] is not None else "local/socket"
                server_port = str(identity[3]) if len(identity) > 3 and identity[3] is not None else "default"

            # 4. Target database exact match verification
            if actual_db != target_db:
                logger.critical(
                    "SECURITY TARGET MISMATCH: Connected database is '%s', but expected target is '%s'. "
                    "Aborting immediately. No DDL or migrations executed.",
                    actual_db,
                    target_db,
                )
                sys.exit(1)

            # 5. Target host verification
            connected_dsn_host = str(getattr(conn.info, "host", "") or "").strip().lower()
            server_ip = str(server_addr or "").strip().lower()
            exp_host_norm = str(expected_host).strip().lower()

            loopback_hosts = {"localhost", "127.0.0.1", "::1"}
            host_matches = False
            if exp_host_norm in loopback_hosts:
                if connected_dsn_host in loopback_hosts or server_ip in loopback_hosts or server_ip == "local/socket":
                    host_matches = True
            elif exp_host_norm in (connected_dsn_host, server_ip):
                host_matches = True

            if not host_matches:
                logger.critical(
                    "SECURITY HOST MISMATCH: Connected host is '%s' (server IP: '%s'), but expected host is '%s'. "
                    "Aborting immediately. No DDL or migrations executed.",
                    connected_dsn_host or "unspecified",
                    server_ip,
                    expected_host,
                )
                sys.exit(1)

            # 6. Target port verification
            connected_port = str(getattr(conn.info, "port", None) or server_port or "").strip()
            exp_port_norm = str(expected_port).strip()
            if connected_port != exp_port_norm:
                logger.critical(
                    "SECURITY PORT MISMATCH: Connected port is '%s', but expected port is '%s'. "
                    "Aborting immediately. No DDL or migrations executed.",
                    connected_port,
                    expected_port,
                )
                sys.exit(1)

            logger.info(
                "Target database verified: '%s' on %s:%s as user '%s'. Proceeding with migration.",
                actual_db,
                expected_host,
                expected_port,
                actual_user,
            )

            # Phase 1: Auth schema setup (unlocked)
            logger.info("Phase 1: Ensuring authentication schema...")
            try:
                users_mod.ensure_auth_schema(conn)
                conn.commit()
                logger.info("Phase 1 complete: Auth schema verified and committed.")
            except Exception as exc:
                conn.rollback()
                logger.critical("Phase 1 failed during auth schema setup: %s", exc)
                sys.exit(1)

            # Phase 2: Sequential versioned migrations under transaction advisory lock 728491035
            logger.info("Phase 2: Executing versioned migrations under transaction advisory lock 728491035...")
            try:
                # mig_mod.run_migrations acquires pg_advisory_xact_lock(728491035) and commits internally
                newly_applied = mig_mod.run_migrations(conn)
                logger.info(
                    "Phase 2 complete: %d migration(s) applied. Advisory lock released.",
                    len(newly_applied),
                )
                if newly_applied:
                    for version in newly_applied:
                        logger.info("  - Applied migration: %s", version)
                else:
                    logger.info("  - Database schema is already up to date.")
            except Exception as exc:
                # mig_mod.run_migrations rolls back internally on exception
                logger.critical("Phase 2 failed during SQL migration execution: %s", exc)
                sys.exit(1)

            # Phase 3: QuickBooks token encryption migration (separate post-migration transaction)
            logger.info("Phase 3: Inspecting QuickBooks tokens for encryption migration...")
            token_summary: Dict[str, Any] = {}
            try:
                token_summary = qbo_mod.migrate_unencrypted_tokens(conn)
            except Exception as exc:
                conn.rollback()
                logger.critical(
                    "Phase 3 failed: QuickBooks token encryption migration encountered error: %s",
                    exc,
                )
                logger.critical("MIGRATION FAILED: Transaction rolled back. Process exiting.")
                sys.exit(1)

            # Evaluate token migration state
            if token_summary.get("status") == "skipped":
                logger.warning(
                    "Phase 3 notice: Token encryption skipped because QBO_TOKEN_ENCRYPTION_KEY is not configured."
                )
            else:
                logger.info(
                    "Phase 3 complete: %d token(s) migrated, %d already encrypted, %d scanned.",
                    token_summary.get("migrated", 0),
                    token_summary.get("already_encrypted", 0),
                    token_summary.get("scanned", 0),
                )

            # Final commit confirming all migration stages
            conn.commit()
            logger.info("All standalone migration phases completed successfully.")

    except SystemExit:
        raise
    except Exception as exc:
        logger.critical("Database connection or execution failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    run_standalone_migrations()
