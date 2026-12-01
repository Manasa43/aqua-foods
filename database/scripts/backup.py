#!/usr/bin/env python3
"""
Automated PostgreSQL Backup Utility for AquaFoods.
Creates compressed, verified PostgreSQL custom-format (-Fc) database dumps,
generates companion SHA-256 manifests, enforces configurable retention policies,
and redacts sensitive credentials from all process logs.
"""

import argparse
import glob
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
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
logger = logging.getLogger("aquafoods.backup")


def mask_credentials(text: str) -> str:
    """Mask passwords and credentials in URLs and text strings."""
    if not text:
        return text
    # Mask postgresql://user:password@host:port/dbname
    masked = re.sub(
        r"(postgres(?:ql)?:\/\/[^:]+:)[^@]+(@)",
        r"\1****\2",
        text,
        flags=re.IGNORECASE,
    )
    # Mask PGPASSWORD=...
    masked = re.sub(
        r"(PGPASSWORD\s*=\s*)([^\s;]+)",
        r"\1****",
        masked,
        flags=re.IGNORECASE,
    )
    return masked


def find_postgres_executable(tool_name: str, env_var: Optional[str] = None) -> str:
    """
    Safely discover a PostgreSQL client executable (e.g., pg_dump, pg_restore, psql).
    Checks:
    1. Explicit environment variable path (e.g. PG_DUMP_PATH)
    2. System PATH
    3. Standard Windows installation paths
    4. Standard Linux/Unix installation paths
    """
    if env_var:
        env_val = os.getenv(env_var)
        if env_val and Path(env_val).is_file():
            return str(Path(env_val).resolve())

    # Check system PATH
    found = shutil.which(tool_name) or shutil.which(f"{tool_name}.exe")
    if found:
        return str(Path(found).resolve())

    # Candidate search patterns
    search_patterns = [
        # Windows standard PostgreSQL installs
        r"C:\Program Files\PostgreSQL\*\bin\{tool}.exe",
        r"C:\Program Files (x86)\PostgreSQL\*\bin\{tool}.exe",
        r"C:\Program Files\PostgreSQL\*\pgAdmin 4\runtime\{tool}.exe",
        # Linux standard PostgreSQL installs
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
        f"PostgreSQL executable '{tool_name}' was not found in PATH or standard installation directories. "
        f"Please set {env_var or 'the corresponding environment variable'}."
    )


def parse_database_url(database_url: str) -> Dict[str, Any]:
    """Parse PostgreSQL connection URL into connection parameter dictionary."""
    if not database_url:
        raise ValueError("DATABASE_URL must not be empty")

    split = urlsplit(database_url)
    if split.scheme not in ("postgresql", "postgres"):
        raise ValueError(f"Unsupported database scheme: {split.scheme}")

    user = unquote(split.username) if split.username else None
    password = unquote(split.password) if split.password else None
    host = split.hostname or "localhost"
    port = split.port or 5432
    dbname = split.path.lstrip("/") if split.path else "abc_seafoods"

    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "dbname": dbname,
    }


def compute_sha256(filepath: Path) -> str:
    """Compute the SHA-256 hexadecimal digest of a file in 64KB chunks."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_archive(archive_path: Path, pg_restore_path: str) -> bool:
    """
    Verify backup archive integrity:
    1. Confirm file exists and is non-empty (> 0 bytes).
    2. Confirm pg_restore --list can parse the table of contents without error.
    """
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive does not exist: {archive_path}")

    size_bytes = archive_path.stat().st_size
    if size_bytes == 0:
        raise ValueError(f"Backup archive is empty (0 bytes): {archive_path}")

    cmd = [pg_restore_path, "--list", str(archive_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"Archive TOC verification failed for {archive_path.name} "
            f"(exit code {result.returncode}): {result.stderr.strip()}"
        )

    logger.info("Verified archive integrity with pg_restore --list: %s (%d bytes)", archive_path.name, size_bytes)
    return True


def apply_secure_file_permissions(filepath: Path) -> None:
    """
    Apply restrictive read/write permissions (chmod 600) on POSIX systems
    to protect sensitive database dumps and manifests from unauthorized local access.
    Gracefully no-ops on Windows to maintain full cross-platform compatibility.
    """
    if os.name != "nt" and filepath.exists():
        try:
            os.chmod(filepath, 0o600)
        except OSError as err:
            logger.warning("Could not set 0600 permissions on %s: %s", filepath.name, err)


def write_sha256_manifest(archive_path: Path, sha256_hex: str) -> Path:
    """Write companion SHA-256 checksum file with restrictive permissions."""
    manifest_path = archive_path.with_suffix(archive_path.suffix + ".sha256")
    manifest_content = f"{sha256_hex}  {archive_path.name}\n"
    manifest_path.write_text(manifest_content, encoding="utf-8")
    apply_secure_file_permissions(manifest_path)
    return manifest_path


def enforce_retention(
    backup_dir: Path,
    retention_days: int = 7,
    min_backups_to_keep: int = 3,
) -> List[Path]:
    """
    Purge expired backup archives while safeguarding newest valid backups:
    - Never delete backups if total count <= min_backups_to_keep.
    - Only purge backups older than retention_days.
    - Also purges corresponding .sha256 manifest companion files.
    """
    if not backup_dir.is_dir():
        return []

    # Identify all .dump files in the directory
    all_dumps = sorted(
        backup_dir.glob("aquafoods_backup_*.dump"),
        key=lambda p: p.stat().st_mtime,
    )

    total_backups = len(all_dumps)
    if total_backups <= min_backups_to_keep:
        logger.info(
            "Retention check: %d backups found (<= minimum to keep: %d). No backups purged.",
            total_backups,
            min_backups_to_keep,
        )
        return []

    cutoff_time = datetime.now(timezone.utc) - timedelta(days=retention_days)
    purged: List[Path] = []

    # Maximum number of backups we are permitted to purge
    max_purge_allowance = total_backups - min_backups_to_keep

    for dump_file in all_dumps:
        if len(purged) >= max_purge_allowance:
            break

        file_mtime = datetime.fromtimestamp(dump_file.stat().st_mtime, tz=timezone.utc)
        if file_mtime < cutoff_time:
            # Purge the dump and companion manifest
            logger.info("Purging expired backup: %s (created: %s)", dump_file.name, file_mtime.isoformat())
            try:
                dump_file.unlink()
                purged.append(dump_file)
                manifest = dump_file.with_suffix(dump_file.suffix + ".sha256")
                if manifest.is_file():
                    manifest.unlink()
            except OSError as err:
                logger.warning("Failed to purge %s: %s", dump_file.name, err)

    return purged


def create_backup(
    backup_dir: Optional[str] = None,
    database_url: Optional[str] = None,
    retention_days: Optional[int] = None,
    min_backups_to_keep: Optional[int] = None,
    pg_dump_path: Optional[str] = None,
    pg_restore_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Execute a full PostgreSQL custom-format backup.
    Guarantees:
    - Credentials are never exposed in logs or command arguments.
    - Archive existence, non-zero size, and TOC are verified.
    - SHA-256 checksum manifest is written.
    - Existing backups are never overwritten.
    - Retention pruning runs only after successful creation and verification.
    """
    # 1. Resolve backup destination directory
    dest_dir = Path(
        backup_dir
        or os.getenv("BACKUP_DIR")
        or Path(__file__).resolve().parents[1] / "backups"
    )
    dest_dir.mkdir(parents=True, exist_ok=True)

    # 2. Resolve database URL & credentials
    db_url = database_url or os.getenv("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL is not set in environment or arguments")
    conn_params = parse_database_url(db_url)

    # 3. Resolve executables
    dump_bin = pg_dump_path or find_postgres_executable("pg_dump", "PG_DUMP_PATH")
    restore_bin = pg_restore_path or find_postgres_executable("pg_restore", "PG_RESTORE_PATH")

    # 4. Generate unique, non-overwriting backup filename
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_filename = f"aquafoods_backup_{timestamp_str}.dump"
    backup_path = dest_dir / backup_filename

    counter = 1
    while backup_path.exists():
        backup_filename = f"aquafoods_backup_{timestamp_str}_{counter}.dump"
        backup_path = dest_dir / backup_filename
        counter += 1

    # 5. Build command line and isolated environment
    cmd = [
        dump_bin,
        "-F", "c",          # Custom format (compressed, supports pg_restore)
        "-d", conn_params["dbname"],
        "-f", str(backup_path),
    ]
    if conn_params["host"]:
        cmd.extend(["-h", conn_params["host"]])
    if conn_params["port"]:
        cmd.extend(["-p", str(conn_params["port"])])
    if conn_params["user"]:
        cmd.extend(["-U", conn_params["user"]])

    sub_env = os.environ.copy()
    if conn_params["password"]:
        sub_env["PGPASSWORD"] = conn_params["password"]

    safe_cmd_str = mask_credentials(" ".join(cmd))
    logger.info("Executing PostgreSQL dump: %s", safe_cmd_str)

    # 6. Run pg_dump subprocess
    result = subprocess.run(
        cmd,
        env=sub_env,
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        # Clean up partial or corrupt file
        if backup_path.exists():
            backup_path.unlink()
        err_msg = mask_credentials(result.stderr.strip() or f"exit code {result.returncode}")
        logger.error("pg_dump execution failed: %s", err_msg)
        raise RuntimeError(f"pg_dump failed: {err_msg}")

    # 7. Verification: Archive size & TOC check
    try:
        verify_archive(backup_path, restore_bin)
        apply_secure_file_permissions(backup_path)
    except Exception as exc:
        if backup_path.exists():
            backup_path.unlink()
        logger.error("Backup archive verification failed: %s", exc)
        raise

    # 8. SHA-256 Checksum generation
    sha256_hex = compute_sha256(backup_path)
    manifest_path = write_sha256_manifest(backup_path, sha256_hex)
    logger.info("Generated SHA-256 checksum: %s (%s)", sha256_hex, manifest_path.name)

    # 9. Retention enforcement (only executed after successful backup & verification)
    r_days = retention_days if retention_days is not None else int(os.getenv("BACKUP_RETENTION_DAYS", "7"))
    min_keep = min_backups_to_keep if min_backups_to_keep is not None else int(os.getenv("MIN_BACKUPS_TO_KEEP", "3"))
    purged_files = enforce_retention(dest_dir, retention_days=r_days, min_backups_to_keep=min_keep)

    return {
        "status": "success",
        "backup_file": str(backup_path),
        "manifest_file": str(manifest_path),
        "size_bytes": backup_path.stat().st_size,
        "sha256": sha256_hex,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "purged_backups": [str(p) for p in purged_files],
    }


def main():
    """Command-line interface entry point."""
    parser = argparse.ArgumentParser(description="AquaFoods PostgreSQL Automated Backup Utility")
    parser.add_argument("--backup-dir", help="Target backup directory (defaults to BACKUP_DIR or database/backups)")
    parser.add_argument("--database-url", help="PostgreSQL connection URL (defaults to DATABASE_URL)")
    parser.add_argument("--retention-days", type=int, help="Retention period in days (defaults to BACKUP_RETENTION_DAYS or 7)")
    parser.add_argument("--min-backups", type=int, help="Minimum number of backups to preserve (defaults to MIN_BACKUPS_TO_KEEP or 3)")
    parser.add_argument("--pg-dump-path", help="Explicit path to pg_dump executable")
    parser.add_argument("--pg-restore-path", help="Explicit path to pg_restore executable")
    args = parser.parse_args()

    try:
        result = create_backup(
            backup_dir=args.backup_dir,
            database_url=args.database_url,
            retention_days=args.retention_days,
            min_backups_to_keep=args.min_backups,
            pg_dump_path=args.pg_dump_path,
            pg_restore_path=args.pg_restore_path,
        )
        logger.info(
            "Backup completed successfully:\n  Archive: %s (%d bytes)\n  SHA-256: %s",
            result["backup_file"],
            result["size_bytes"],
            result["sha256"],
        )
        if result["purged_backups"]:
            logger.info("Purged %d expired backup(s)", len(result["purged_backups"]))
        sys.exit(0)
    except Exception as exc:
        logger.critical("Backup failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

