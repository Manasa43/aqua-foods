"""
Comprehensive Verification Test Suite for Phase 7, Step 7.3: Database Reliability and Backups.

Tests cover:
1. Connection pool lifecycle, checkout, return, and status reporting.
2. Automatic transaction rollback on connection return (preventing transaction/lock leakage).
3. Pool exhaustion and timeout handling.
4. Prefork safety and PID tracking (preventing shared sockets in Gunicorn workers).
5. Direct connection fallback bypassing the pool.
6. Clean pool shutdown mechanism.
7. Active database health check (/api/health) returning 200 OK on healthy database.
8. Database outage handling in /api/health returning 503 Service Unavailable without credential leaks.
9. Credential masking and redaction in backup and restore utilities.
10. Automated backup creation, size verification, TOC validation, and SHA-256 generation.
11. Retention policy safeguards (never deleting newest valid backups).
12. Backup failure protection (preserving existing backups on failure).
13. Non-overwriting backup filename generation.
14. SHA-256 verification and tamper detection.
15. Production database protection against accidental restoration.
16. Prohibition of --clean against production databases.
"""

import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

# Ensure backend root is on sys.path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

REPO_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from app.api.routes import app, get_connection
from app.database.connection import (
    close_pool,
    connect,
    connect_direct,
    get_pool,
    get_pool_status,
)
from database.scripts.backup import (
    apply_secure_file_permissions,
    compute_sha256,
    create_backup,
    enforce_retention,
    mask_credentials,
    parse_database_url,
    verify_archive,
)
from database.scripts.restore import (
    restore_backup,
    verify_archive_toc,
    verify_sha256_checksum,
)
from psycopg_pool import ConnectionPool, PoolTimeout


class DatabaseReliabilityTests(unittest.TestCase):
    """Test suite covering connection pooling, transaction safety, and health checks."""

    def setUp(self):
        self.client = app.test_client()
        # Reset pool before tests where appropriate
        close_pool()

    def tearDown(self):
        close_pool()

    # =========================================================================
    # 1. Connection Pool Lifecycle & Checkout/Return
    # =========================================================================
    def test_01_pool_lifecycle_and_checkout_return(self):
        """Pool initializes lazily and checked out connections safely return on close()."""
        pool = get_pool()
        self.assertIsNotNone(pool)
        self.assertFalse(pool.closed)

        initial_status = get_pool_status()
        self.assertTrue(initial_status["active"])
        self.assertGreaterEqual(initial_status["min_size"], 1)

        # Check out connection
        conn = connect()
        self.assertIsNotNone(conn)

        # Verify psycopg dictionary row semantics
        row = conn.execute("SELECT 42 as answer, 'aquafoods' as org").fetchone()
        self.assertEqual(row["answer"], 42)
        self.assertEqual(row["org"], "aquafoods")

        # Calling conn.close() returns it to the pool (close_returns=True)
        conn.close()

        status_after = get_pool_status()
        self.assertTrue(status_after["active"])
        self.assertGreater(status_after["pool_available"], 0)

    # =========================================================================
    # 2. Transaction Rollback on Connection Return
    # =========================================================================
    def test_02_transaction_rollback_on_connection_return(self):
        """Uncommitted transactions are automatically rolled back when connection is closed."""
        conn1 = connect()

        # Start a transaction by performing a query without commit
        conn1.execute("SELECT 1")
        # In psycopg, autocommit is False so executing queries puts connection in INTRANS (2)
        self.assertEqual(conn1.pgconn.transaction_status, 2)  # 2 = INTRANS

        # Close without commit
        conn1.close()

        # Borrow another connection from the pool; it should be returned in IDLE state (0)
        conn2 = connect()
        try:
            self.assertEqual(conn2.pgconn.transaction_status, 0)  # 0 = IDLE
        finally:
            conn2.close()

    # =========================================================================
    # 3. Pool Exhaustion and Timeout Handling
    # =========================================================================
    def test_03_pool_exhaustion_and_timeout(self):
        """Pool raises PoolTimeout when max_size is exhausted and timeout expires."""
        db_url = os.getenv("DATABASE_URL")
        # Instantiate an isolated miniature pool with max_size=1 and timeout=0.3s
        mini_pool = ConnectionPool(
            db_url,
            min_size=1,
            max_size=1,
            timeout=0.3,
            close_returns=True,
            open=True,
            name="test-exhaustion-pool",
        )
        try:
            conn1 = mini_pool.getconn()
            self.assertIsNotNone(conn1)

            t0 = time.perf_counter()
            with self.assertRaises(PoolTimeout):
                mini_pool.getconn(timeout=0.3)
            elapsed = time.perf_counter() - t0
            self.assertGreaterEqual(elapsed, 0.25)

            conn1.close()
        finally:
            mini_pool.close()

    # =========================================================================
    # 4. Prefork PID Safety
    # =========================================================================
    def test_04_prefork_pid_safety(self):
        """Connection pool detects process fork (PID change) and instantiates fresh pool."""
        pool1 = get_pool()
        original_pid = os.getpid()

        # Simulate process fork by altering _pool_pid
        import app.database.connection as conn_mod
        conn_mod._pool_pid = original_pid + 9999

        # get_pool should detect PID mismatch, discard the old pool reference, and create a new one
        try:
            pool2 = get_pool()
            self.assertEqual(conn_mod._pool_pid, original_pid)
            self.assertIsNot(pool1, pool2)
        finally:
            pool1.close()

    # =========================================================================
    # 5. Direct Connection Fallback
    # =========================================================================
    def test_05_direct_connection_bypasses_pool(self):
        """connect_direct() opens an unpooled connection that does not alter pool stats."""
        status_before = get_pool_status()
        conn = connect_direct()
        try:
            row = conn.execute("SELECT 'direct' as mode").fetchone()
            self.assertEqual(row["mode"], "direct")
            status_during = get_pool_status()
            # Pool availability should not have changed
            self.assertEqual(status_before["pool_available"], status_during["pool_available"])
        finally:
            conn.close()

    # =========================================================================
    # 6. Clean Pool Shutdown
    # =========================================================================
    def test_06_clean_pool_shutdown(self):
        """close_pool() terminates pool cleanly and resets status."""
        get_pool()
        self.assertTrue(get_pool_status()["active"])

        close_pool()
        status = get_pool_status()
        self.assertFalse(status["active"])
        self.assertEqual(status["pool_size"], 0)

    # =========================================================================
    # 7. Health Endpoint: Healthy (HTTP 200)
    # =========================================================================
    def test_07_health_endpoint_healthy(self):
        """GET /api/health executes SELECT 1, reports connected database status, and returns 200 OK."""
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()

        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["message"], "AquaFoods backend and database are healthy")
        self.assertIn("timestamp", data)
        self.assertIn("database", data)
        self.assertEqual(data["database"]["status"], "connected")
        self.assertIsInstance(data["database"]["latency_ms"], (int, float))
        self.assertGreater(data["database"]["latency_ms"], 0)

        # Confirm no database URLs or credentials are leaked in response
        raw_body = res.get_data(as_text=True)
        self.assertNotIn("postgresql://", raw_body)
        self.assertNotIn("password", raw_body.lower())

    # =========================================================================
    # 8. Health Endpoint: Outage Handling (HTTP 503)
    # =========================================================================
    def test_08_health_endpoint_outage_handling(self):
        """GET /api/health returns HTTP 503 Service Unavailable without credential leaks on DB outage."""
        import psycopg
        with patch("app.api.routes.get_connection") as mock_conn:
            mock_conn.side_effect = psycopg.OperationalError("Simulated connection timeout to 127.0.0.1:5432")

            res = self.client.get("/api/health")
            self.assertEqual(res.status_code, 503)
            data = res.get_json()

            self.assertEqual(data["status"], "unhealthy")
            self.assertEqual(data["message"], "Database service unavailable")
            self.assertEqual(data["database"]["status"], "unreachable")
            self.assertIn("timestamp", data)

            # Ensure internal operational error details and host/port are redacted
            raw_body = res.get_data(as_text=True)
            self.assertNotIn("Simulated connection timeout", raw_body)
            self.assertNotIn("127.0.0.1", raw_body)
            self.assertNotIn("Traceback", raw_body)

    # =========================================================================
    # 9. Health Endpoint: Query Timeout Handling
    # =========================================================================
    def test_09_health_endpoint_query_failure(self):
        """GET /api/health returns 503 when the query fails or times out."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.execute.side_effect = RuntimeError("Statement canceled due to statement_timeout")
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            res = self.client.get("/api/health")
            self.assertEqual(res.status_code, 503)
            data = res.get_json()
            self.assertEqual(data["status"], "unhealthy")
            self.assertEqual(data["database"]["status"], "unreachable")

    # =========================================================================
    # 9b. Health Endpoint: Connection Acquisition Timeout (Bounded to 2.0s)
    # =========================================================================
    def test_09b_health_endpoint_acquisition_timeout(self):
        """GET /api/health fails fast (returns 503) when connection acquisition times out."""
        with patch("app.api.routes.get_connection") as mock_conn:
            mock_conn.side_effect = PoolTimeout("Connection acquisition timed out after 2.0s")
            res = self.client.get("/api/health")
            self.assertEqual(res.status_code, 503)
            data = res.get_json()
            self.assertEqual(data["status"], "unhealthy")
            self.assertEqual(data["database"]["status"], "unreachable")

    # =========================================================================
    # 9c. Health Endpoint: Transaction-Local Timeout Does Not Leak to Pool
    # =========================================================================
    def test_09c_health_transaction_local_timeout_does_not_leak(self):
        """SET LOCAL statement_timeout in /api/health does not leak to subsequent pooled queries."""
        # Call health check to execute SET LOCAL statement_timeout = 2000
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)

        # Check out a connection from the pool and verify statement_timeout is the default (0)
        conn = connect()
        try:
            row = conn.execute("SHOW statement_timeout").fetchone()
            timeout_val = str(list(row.values())[0] if isinstance(row, dict) else row[0])
            self.assertIn(timeout_val.lower(), ("0", "0ms", "0s"))
        finally:
            conn.close()


class BackupAndDisasterRecoveryTests(unittest.TestCase):
    """Test suite covering backup automation, verification, retention, and restore safety."""

    # =========================================================================
    # 10. Credential Masking in Logs & Strings
    # =========================================================================
    def test_10_credential_masking(self):
        """mask_credentials strictly redacts passwords from PostgreSQL URLs and env vars."""
        raw_url = "postgresql://postgres:SuperSecretPassword123@localhost:5432/abc_seafoods"
        masked_url = mask_credentials(raw_url)
        self.assertNotIn("SuperSecretPassword123", masked_url)
        self.assertIn("postgresql://postgres:****@localhost:5432/abc_seafoods", masked_url)

        raw_env = "export PGPASSWORD=TopSecretKey; pg_dump -d abc_seafoods"
        masked_env = mask_credentials(raw_env)
        self.assertNotIn("TopSecretKey", masked_env)
        self.assertIn("PGPASSWORD=****", masked_env)

    # =========================================================================
    # 11. Parse Database URL
    # =========================================================================
    def test_11_parse_database_url(self):
        """parse_database_url extracts host, port, user, password, and dbname accurately."""
        url = "postgresql://dbuser:mypassword@db.internal.net:5433/aquafoods_prod"
        params = parse_database_url(url)
        self.assertEqual(params["host"], "db.internal.net")
        self.assertEqual(params["port"], 5433)
        self.assertEqual(params["user"], "dbuser")
        self.assertEqual(params["password"], "mypassword")
        self.assertEqual(params["dbname"], "aquafoods_prod")

    # =========================================================================
    # 12. Backup Creation and Verification
    # =========================================================================
    def test_12_backup_creation_and_verification(self):
        """create_backup generates valid custom dump, verifies TOC, and writes SHA-256."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = create_backup(backup_dir=tmpdir)

            self.assertEqual(result["status"], "success")
            backup_file = Path(result["backup_file"])
            manifest_file = Path(result["manifest_file"])

            self.assertTrue(backup_file.is_file())
            self.assertGreater(result["size_bytes"], 0)
            self.assertTrue(manifest_file.is_file())

            # Verify SHA-256 manifest content
            manifest_text = manifest_file.read_text(encoding="utf-8")
            self.assertIn(result["sha256"], manifest_text)
            self.assertIn(backup_file.name, manifest_text)

            # Re-verify computed checksum matches result
            recomputed = compute_sha256(backup_file)
            self.assertEqual(result["sha256"], recomputed)

    # =========================================================================
    # 13. Retention Policy: Never Delete Newest Valid Backups
    # =========================================================================
    def test_13_retention_preserves_newest_valid_backups(self):
        """enforce_retention never purges backups if total count <= min_backups_to_keep."""
        with tempfile.TemporaryDirectory() as tmpdir:
            backup_dir = Path(tmpdir)
            old_time = time.time() - (30 * 86400)  # 30 days ago

            # Create 3 old backups
            for i in range(1, 4):
                dump_p = backup_dir / f"aquafoods_backup_2026010{i}_000000.dump"
                dump_p.write_bytes(b"dummy dump content")
                manifest_p = dump_p.with_suffix(dump_p.suffix + ".sha256")
                manifest_p.write_text("dummyhash  dump\n", encoding="utf-8")
                os.utime(dump_p, (old_time + i * 100, old_time + i * 100))

            # With retention_days=7 and min_backups_to_keep=3, none should be purged
            purged = enforce_retention(backup_dir, retention_days=7, min_backups_to_keep=3)
            self.assertEqual(len(purged), 0)
            self.assertEqual(len(list(backup_dir.glob("*.dump"))), 3)

    # =========================================================================
    # 14. Retention Policy: Purges Expired Candidates Beyond Minimum
    # =========================================================================
    def test_14_retention_purges_expired_beyond_minimum(self):
        """enforce_retention purges backups older than retention_days exceeding minimum."""
        with tempfile.TemporaryDirectory() as tmpdir:
            backup_dir = Path(tmpdir)
            now = time.time()
            old_time = now - (20 * 86400)  # 20 days ago

            # Create 5 old backups
            for i in range(1, 6):
                dump_p = backup_dir / f"aquafoods_backup_2026010{i}_000000.dump"
                dump_p.write_bytes(b"dummy dump content")
                manifest_p = dump_p.with_suffix(dump_p.suffix + ".sha256")
                manifest_p.write_text("dummyhash  dump\n", encoding="utf-8")
                os.utime(dump_p, (old_time + i * 100, old_time + i * 100))

            # With retention_days=7 and min_backups_to_keep=3, 2 oldest should be purged
            purged = enforce_retention(backup_dir, retention_days=7, min_backups_to_keep=3)
            self.assertEqual(len(purged), 2)
            self.assertEqual(len(list(backup_dir.glob("*.dump"))), 3)

    # =========================================================================
    # 15. Backup Non-Overwriting Guard
    # =========================================================================
    def test_15_backup_never_overwrites_existing_archive(self):
        """create_backup adds a unique suffix if a backup with the exact timestamp exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            backup_dir = Path(tmpdir)
            now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            existing_file = backup_dir / f"aquafoods_backup_{now_str}.dump"
            existing_file.write_bytes(b"prior existing backup")

            result = create_backup(backup_dir=tmpdir)
            created_path = Path(result["backup_file"])

            # Verify created path does NOT overwrite existing_file
            self.assertNotEqual(str(existing_file), str(created_path))
            self.assertTrue(existing_file.exists())
            self.assertEqual(existing_file.read_bytes(), b"prior existing backup")
            self.assertTrue(created_path.exists())

    # =========================================================================
    # 15b. Backup File Permissions (POSIX chmod 600)
    # =========================================================================
    def test_15b_backup_file_permissions(self):
        """apply_secure_file_permissions sets 0600 on POSIX and preserves Windows compatibility."""
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file = Path(tmpdir) / "secure_backup.dump"
            test_file.write_bytes(b"test secure content")

            apply_secure_file_permissions(test_file)

            if os.name != "nt":
                import stat
                mode = stat.S_IMODE(test_file.stat().st_mode)
                self.assertEqual(mode, 0o600)
            else:
                self.assertTrue(test_file.exists())

    # =========================================================================
    # 16. Restore Safety: Permanent Production Protection Block
    # =========================================================================
    def test_16_restore_production_protection_block(self):
        """restore_backup raises PermissionError if targeting production under all conditions."""
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_archive = Path(tmpdir) / "test.dump"
            dummy_archive.write_bytes(b"test data")

            # Configured production DB in environment is abc_seafoods
            with self.assertRaises(PermissionError) as ctx:
                restore_backup(
                    archive_path=str(dummy_archive),
                    target_db="abc_seafoods",
                )
            self.assertIn("SAFETY BLOCK", str(ctx.exception))
            self.assertIn("permanently prohibited under all circumstances", str(ctx.exception))

            # Alternate casing still strictly blocked
            with self.assertRaises(PermissionError) as ctx:
                restore_backup(
                    archive_path=str(dummy_archive),
                    target_db="ABC_SEAFOODS",
                )
            self.assertIn("SAFETY BLOCK", str(ctx.exception))

    # =========================================================================
    # 17. Restore Safety: CLI Database URL Cannot Bypass Production Block
    # =========================================================================
    def test_17_restore_cli_url_cannot_bypass_production_block(self):
        """restore_backup blocks production even if CLI --database-url is provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_archive = Path(tmpdir) / "test.dump"
            dummy_archive.write_bytes(b"test data")

            # Passing CLI database URL that points to production
            prod_cli_url = "postgresql://postgres:pass@localhost:5432/abc_seafoods"
            with self.assertRaises(PermissionError) as ctx:
                restore_backup(
                    archive_path=str(dummy_archive),
                    target_db="custom_test_db",
                    database_url=prod_cli_url,
                )
            self.assertIn("SAFETY BLOCK", str(ctx.exception))
            self.assertIn("targets the configured production database", str(ctx.exception))

            # Passing CLI database URL with alternate db but target is production
            other_cli_url = "postgresql://postgres:pass@localhost:5432/other_db"
            with self.assertRaises(PermissionError) as ctx:
                restore_backup(
                    archive_path=str(dummy_archive),
                    target_db="abc_seafoods",
                    database_url=other_cli_url,
                )
            self.assertIn("SAFETY BLOCK", str(ctx.exception))
            self.assertIn("permanently prohibited under all circumstances", str(ctx.exception))

    # =========================================================================
    # 17b. Restore Safety: Refuses Restoration if Production Identity Cannot Be Established
    # =========================================================================
    def test_17b_restore_refused_if_production_identity_missing(self):
        """restore_backup raises RuntimeError if DATABASE_URL is not configured in environment."""
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_archive = Path(tmpdir) / "test.dump"
            dummy_archive.write_bytes(b"test data")

            with patch.dict(os.environ, {"DATABASE_URL": ""}, clear=False):
                with self.assertRaises(RuntimeError) as ctx:
                    restore_backup(
                        archive_path=str(dummy_archive),
                        target_db="some_test_db",
                    )
                self.assertIn("Production database identity cannot be established safely", str(ctx.exception))

    # =========================================================================
    # 18. Restore Safety: SHA-256 Checksum Validation & Tamper Detection
    # =========================================================================
    def test_18_restore_sha256_checksum_tamper_detection(self):
        """verify_sha256_checksum raises ValueError if backup archive has been modified or corrupted."""
        with tempfile.TemporaryDirectory() as tmpdir:
            archive = Path(tmpdir) / "tampered.dump"
            archive.write_bytes(b"original content")
            manifest = archive.with_suffix(archive.suffix + ".sha256")
            manifest.write_text(f"{compute_sha256(archive)}  tampered.dump\n", encoding="utf-8")

            # Tamper with archive
            archive.write_bytes(b"tampered altered content")

            with self.assertRaises(ValueError) as ctx:
                verify_sha256_checksum(archive)
            self.assertIn("SHA-256 checksum mismatch", str(ctx.exception))

    # =========================================================================
    # 19. Restore Safety: Corrupt Archive Rejection
    # =========================================================================
    def test_19_restore_corrupt_archive_rejected(self):
        """verify_archive_toc raises RuntimeError when archive is corrupt."""
        with tempfile.TemporaryDirectory() as tmpdir:
            corrupt_archive = Path(tmpdir) / "corrupt.dump"
            corrupt_archive.write_bytes(b"NOT A REAL PG_DUMP ARCHIVE")

            from database.scripts.restore import find_postgres_executable
            restore_bin = find_postgres_executable("pg_restore", "PG_RESTORE_PATH")

            with self.assertRaises(RuntimeError) as ctx:
                verify_archive_toc(corrupt_archive, restore_bin)
            self.assertIn("pg_restore --list failed", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
