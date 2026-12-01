"""
Versioned PostgreSQL migration runner for AquaFoods.
Applies numbered SQL files from database/migrations/ safely inside transactions
and records applied versions in schema_migrations.
"""

import logging
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger("aquafoods.database.migrations")

# Fixed advisory lock key for AquaFoods schema migrations
MIGRATION_ADVISORY_LOCK_KEY = 728491035


def get_migrations_dir() -> Path:
    """Resolve the database/migrations directory from repository root."""
    repo_root = Path(__file__).resolve().parents[3]
    migrations_dir = repo_root / "database" / "migrations"
    if not migrations_dir.is_dir():
        raise RuntimeError(f"Migrations directory not found: {migrations_dir}")
    return migrations_dir


def ensure_migrations_table(connection) -> None:
    """Ensure the schema_migrations tracking table exists."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def list_migration_files(migrations_dir: Optional[Path] = None) -> List[Path]:
    """Return sorted list of .sql migration files."""
    directory = migrations_dir or get_migrations_dir()
    files = sorted(p for p in directory.glob("*.sql") if p.is_file())
    return files


def _parse_migration_version_and_name(file_path: Path) -> tuple[str, str]:
    stem = file_path.stem
    if "_" in stem:
        version, name = stem.split("_", 1)
    else:
        version, name = stem, stem
    return version.strip(), name.strip()


def get_applied_migrations(connection) -> List[Dict[str, str]]:
    """Return all applied migrations ordered by version."""
    ensure_migrations_table(connection)
    rows = connection.execute(
        """
        SELECT version, name, applied_at
        FROM schema_migrations
        ORDER BY version ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def run_migrations(connection, migrations_dir: Optional[Path] = None) -> List[str]:
    """
    Apply all pending SQL migrations in version order.
    Uses a PostgreSQL transaction-scoped advisory lock to prevent concurrent races.
    Returns a list of newly applied migration versions.
    """
    files = list_migration_files(migrations_dir)
    newly_applied: List[str] = []

    try:
        # Acquire transaction-scoped advisory lock so concurrent startups serialize cleanly
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,))
        ensure_migrations_table(connection)

        existing_rows = connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchall()
        applied_versions = {row["version"] for row in existing_rows}

        for file_path in files:
            version, name = _parse_migration_version_and_name(file_path)
            if version in applied_versions:
                continue

            sql_content = file_path.read_text(encoding="utf-8").strip()
            if sql_content:
                connection.execute(sql_content)

            connection.execute(
                """
                INSERT INTO schema_migrations (version, name)
                VALUES (%s, %s)
                ON CONFLICT (version) DO NOTHING
                """,
                (version, name),
            )
            newly_applied.append(version)
            applied_versions.add(version)
            logger.info("Applied database migration %s (%s)", version, name)

        connection.commit()
        return newly_applied
    except Exception:
        connection.rollback()
        raise

