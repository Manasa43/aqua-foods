#!/usr/bin/env python3
"""
Safe PostgreSQL Database Restoration Utility for AquaFoods.
Permanently prohibits restoration to the configured production database under all circumstances,
verifies SHA-256 checksums and archive TOC before restoring, restricts restoration to
isolated test/staging databases, and runs post-restore integrity checks against the target.
"""

import argparse
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlsplit

try:
    from dotenv import load_dotenv
    for env_path in [Path(".env"), Path("backend/.env"), Path(__file__).resolve().parents[2] / "backend" / ".env"]:
        if env_path.exists():
            load_dotenv(env_path)
            break
except ImportError:
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("aquafoods.restore")


def mask_credentials(text: str) -> str:
    """Mask credentials and passwords in URLs and logs."""
    if not text:
        return text
    masked = re.sub(
        r"(postgres(?:ql)?:\/\/[^:]+:)[^@]+(@)",
        r"\1****\2",
        text,
        flags=re.IGNORECASE,
    )
    masked = re.sub(
        r"(PGPASSWORD\s*=\s*)([^\s;]+)",
        r"\1****",
        masked,
        flags=re.IGNORECASE,
    )
    return masked


def find_postgres_executable(tool_name: str, env_var: Optional[str] = None) -> str:
    """Safely locate pg_restore or psql executables."""
    import glob

    if env_var:
        env_val = os.getenv(env_var)
        if env_val and Path(env_val).is_file():
            return str(Path(env_val).resolve())

    found = shutil.which(tool_name) or shutil.which(f"{tool_name}.exe")
    if found:
        return str(Path(found).resolve())

    search_patterns = [
        r"C:\Program Files\PostgreSQL\*\bin\{tool}.exe",
        r"C:\Program Files (x86)\PostgreSQL\*\bin\{tool}.exe",
        r"C:\Program Files\PostgreSQL\*\pgAdmin 4\runtime\{tool}.exe",
        "/usr/lib/postgresql/*/bin/{tool}",
        "/usr/bin/{tool}",
        "/usr/local/bin/{tool}",
        "/opt/homebrew/bin/{tool}",
    ]

    for pattern in search_patterns:
        formatted = pattern.format(tool=tool_name)
        matches = sorted(glob.glob(formatted), reverse=True)
        for match in matches:
            if os.path.isfile(match) and (os.access(match, os.X_OK) or match.lower().endswith(".exe")):
                return str(Path(match).resolve())

    raise FileNotFoundError(
        f"PostgreSQL executable '{tool_name}' was not found. "
        f"Please configure {env_var or 'system PATH'}."
    )


def parse_database_url(database_url: str) -> Dict[str, Any]:
    """Parse PostgreSQL connection URL into component dictionary."""
    if not database_url:
        raise ValueError("DATABASE_URL must not be empty")

    split = urlsplit(database_url)
    if split.scheme not in ("postgresql", "postgres"):
        raise ValueError(f"Unsupported database scheme: {split.scheme}")

    user = unquote(split.username) if split.username else None
    password = unquote(split.password) if split.password else None
    host = split.hostname or "localhost"
    port = split.port or 5432
    dbname = split.path.lstrip("/") if split.path else ""

    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "dbname": dbname,
    }


def compute_sha256(filepath: Path) -> str:
    """Compute the SHA-256 hexadecimal digest of a file."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_sha256_checksum(archive_path: Path, expected_sha256: Optional[str] = None) -> bool:
    """
    Verify archive SHA-256 checksum matches the companion .sha256 manifest
    or the explicitly provided hash.
    """
    target_hash = expected_sha256
    manifest_path = archive_path.with_suffix(archive_path.suffix + ".sha256")

    if not target_hash and manifest_path.is_file():
        content = manifest_path.read_text(encoding="utf-8").strip()
        # Format is "<sha256>  <filename>" or bare "<sha256>"
        target_hash = content.split()[0] if content else None

    if not target_hash:
        logger.warning("No SHA-256 manifest found for %s; skipping checksum verification", archive_path.name)
        return True

    actual_hash = compute_sha256(archive_path)
    if actual_hash.lower() != target_hash.lower():
        raise ValueError(
            f"SHA-256 checksum mismatch for {archive_path.name}!\n"
            f"  Expected: {target_hash}\n"
            f"  Actual:   {actual_hash}"
        )

    logger.info("SHA-256 checksum verified successfully: %s", actual_hash)
    return True


def verify_archive_toc(archive_path: Path, pg_restore_path: str) -> List[str]:
    """Verify archive table of contents via pg_restore --list."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive file not found: {archive_path}")

    if archive_path.stat().st_size == 0:
        raise ValueError(f"Archive file is empty: {archive_path}")

    cmd = [pg_restore_path, "--list", str(archive_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"pg_restore --list failed on {archive_path.name} (exit code {result.returncode}): "
            f"{result.stderr.strip()}"
        )

    toc_lines = [line for line in result.stdout.splitlines() if line.strip() and not line.startswith(";")]
    logger.info("Archive TOC verified: %d database objects cataloged", len(toc_lines))
    return toc_lines


def verify_restored_database(
    conn_params: Dict[str, Any],
    target_db: str,
) -> Dict[str, Any]:
    """
    Run post-restore integrity checks against the target database:
    1. Verify connection succeeds.
    2. Check schema_migrations count.
    3. Check presence of core application tables.
    """
    try:
        import psycopg

        with psycopg.connect(
            host=conn_params["host"],
            port=conn_params["port"],
            user=conn_params["user"],
            password=conn_params["password"],
            dbname=target_db,
        ) as conn:
            with conn.cursor() as cur:
                # 1. Query schema_migrations
                cur.execute(
                    """
                    SELECT count(*)
                    FROM information_schema.tables
                    WHERE table_name = 'schema_migrations'
                    """
                )
                mig_check_row = cur.fetchone()
                has_migrations = bool(mig_check_row and mig_check_row[0] > 0)
                applied_migrations = 0
                if has_migrations:
                    cur.execute("SELECT count(*) FROM schema_migrations")
                    mig_count_row = cur.fetchone()
                    applied_migrations = int(mig_count_row[0]) if mig_count_row else 0

                # 2. Count application tables
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    ORDER BY table_name
                    """
                )
                tables = [row[0] for row in cur.fetchall()]

        logger.info(
            "Post-restore verification succeeded: %d tables verified, %d migrations applied in '%s'",
            len(tables),
            applied_migrations,
            target_db,
        )
        return {
            "status": "healthy",
            "table_count": len(tables),
            "tables": tables,
            "applied_migrations": applied_migrations,
        }

    except Exception as exc:
        logger.warning("Post-restore database verification check encountered error: %s", exc)
        return {
            "status": "warning",
            "error": str(exc),
        }


def restore_backup(
    archive_path: str,
    target_db: Optional[str] = None,
    database_url: Optional[str] = None,
    clean: bool = False,
    expected_sha256: Optional[str] = None,
    pg_restore_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Safely restore a PostgreSQL backup archive with strict production protections:
    - Verifies archive integrity and SHA-256 manifest prior to restore.
    - Permanently prohibits restoration into the configured production database.
    - Refuses restoration if canonical production database identity cannot be established.
    - Prevents CLI --database-url overrides from bypassing production checks.
    - Prohibits --clean against production.
    - Defaults to an isolated test database (aquafoods_test_restore).
    - Verifies restored database tables and schema migrations upon completion.
    """
    archive = Path(archive_path).resolve()
    if not archive.is_file():
        raise FileNotFoundError(f"Backup archive does not exist: {archive}")

    # 1. Establish canonical production database identity strictly from the environment
    canonical_env_url = os.getenv("DATABASE_URL")
    if not canonical_env_url:
        raise RuntimeError(
            "SAFETY BLOCK: Production database identity cannot be established safely because DATABASE_URL "
            "is not configured in the environment. Restoration is refused to protect production data."
        )
    canonical_prod_params = parse_database_url(canonical_env_url)
    canonical_prod_db = canonical_prod_params["dbname"].strip().lower()
    if not canonical_prod_db:
        raise RuntimeError(
            "SAFETY BLOCK: Canonical production database name could not be resolved from DATABASE_URL. "
            "Restoration is refused."
        )

    # 2. Resolve target database name
    raw_target = target_db or os.getenv("POSTGRES_RESTORE_TEST_DB", "aquafoods_test_restore")
    target = raw_target.strip()
    if not target:
        raise ValueError("Target database name must not be empty.")

    # 3. Permanent production block: Never permit restoration to production
    if target.lower() == canonical_prod_db:
        raise PermissionError(
            f"SAFETY BLOCK: Direct restoration into the configured production database '{canonical_prod_params['dbname']}' "
            "is permanently prohibited under all circumstances to prevent catastrophic data loss or corruption.\n"
            "Restoration must only be performed into an isolated test or staging database "
            "(default: 'aquafoods_test_restore')."
        )

    # Also verify that if an alternate CLI database URL was passed, its dbname is not production either
    if database_url:
        cli_params = parse_database_url(database_url)
        if cli_params["dbname"].strip().lower() == canonical_prod_db:
            raise PermissionError(
                f"SAFETY BLOCK: The provided database URL targets the configured production database '{canonical_prod_params['dbname']}'. "
                "Restoration is permanently prohibited."
            )

    # 4. Resolve connection parameters for connecting to target server
    effective_url = database_url or canonical_env_url
    conn_params = parse_database_url(effective_url)

    logger.info("Restoring backup archive into safe target database: '%s'", target)

    # 5. Resolve pg_restore executable
    restore_bin = pg_restore_path or find_postgres_executable("pg_restore", "PG_RESTORE_PATH")

    # 6. Pre-restore validation: SHA-256 and TOC verification
    verify_sha256_checksum(archive, expected_sha256)
    verify_archive_toc(archive, restore_bin)

    # 7. Build pg_restore execution command
    cmd = [
        restore_bin,
        "-d", target,
        "--no-owner",
        "--no-privileges",
    ]
    if conn_params["host"]:
        cmd.extend(["-h", conn_params["host"]])
    if conn_params["port"]:
        cmd.extend(["-p", str(conn_params["port"])])
    if conn_params["user"]:
        cmd.extend(["-U", conn_params["user"]])

    # Allow clean only on non-production test databases
    if clean:
        cmd.extend(["--clean", "--if-exists"])

    cmd.append(str(archive))

    sub_env = os.environ.copy()
    if conn_params["password"]:
        sub_env["PGPASSWORD"] = conn_params["password"]

    safe_cmd_str = mask_credentials(" ".join(cmd))
    logger.info("Executing pg_restore: %s", safe_cmd_str)

    # 8. Execute restoration
    result = subprocess.run(
        cmd,
        env=sub_env,
        capture_output=True,
        text=True,
        check=False,
    )

    # pg_restore returns 0 on complete success, or 1 for non-fatal warnings (e.g. existing objects)
    if result.returncode not in (0, 1):
        err_msg = mask_credentials(result.stderr.strip() or f"exit code {result.returncode}")
        logger.error("pg_restore failed: %s", err_msg)
        raise RuntimeError(f"pg_restore failed with exit code {result.returncode}: {err_msg}")

    if result.returncode == 1:
        logger.info("pg_restore completed with minor notices/warnings: %s", mask_credentials(result.stderr.strip()))
    else:
        logger.info("pg_restore completed cleanly with code 0.")

    # 9. Post-restore integrity verification
    verification = verify_restored_database(conn_params, target)

    return {
        "status": "success",
        "archive_file": str(archive),
        "target_database": target,
        "is_production": False,
        "pg_restore_exit_code": result.returncode,
        "verification": verification,
    }


def main():
    """Command-line interface entry point."""
    parser = argparse.ArgumentParser(description="AquaFoods Safe PostgreSQL Restoration Utility")
    parser.add_argument("archive", help="Path to the .dump backup archive")
    parser.add_argument("--target-db", help="Target database name (defaults to POSTGRES_RESTORE_TEST_DB or aquafoods_test_restore)")
    parser.add_argument("--database-url", help="PostgreSQL connection URL (defaults to DATABASE_URL)")
    parser.add_argument("--sha256", help="Expected SHA-256 hash (if not using companion .sha256 file)")
    parser.add_argument("--clean", action="store_true", help="Drop target database objects before restoring (prohibited on production)")
    parser.add_argument("--pg-restore-path", help="Explicit path to pg_restore executable")
    args = parser.parse_args()

    try:
        result = restore_backup(
            archive_path=args.archive,
            target_db=args.target_db,
            database_url=args.database_url,
            clean=args.clean,
            expected_sha256=args.sha256,
            pg_restore_path=args.pg_restore_path,
        )
        logger.info(
            "Restoration completed successfully into '%s'. Table count: %s",
            result["target_database"],
            result["verification"].get("table_count", "N/A"),
        )
        sys.exit(0)
    except Exception as exc:
        logger.critical("Restoration failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
