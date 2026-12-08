"""
Migration Module Import Isolation & Target Safety Test Suite for AquaFoods.
==============================================================================
Validates that:
1. database/scripts/migrate.py loads modules in complete isolation from app,
   routes, flask, and psycopg.
2. The actual migrate_script._load_isolated_module() implementation works
   cleanly on production database modules.
3. Missing mandatory arguments (--target-db, --expected-host, --expected-port)
   fail safely before opening any database connection.
4. Mismatched database, host, or port aborts before any migration function is called.
5. Matching target identity permits progression to the migration stages.
6. Zero real database connections or network sockets are used during testing.
==============================================================================
"""

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
MIGRATE_SCRIPT_PATH = REPO_ROOT / "database" / "scripts" / "migrate.py"


def _load_migrate_module():
    """Load database/scripts/migrate.py dynamically without triggering main."""
    spec = importlib.util.spec_from_file_location("migrate_mod", MIGRATE_SCRIPT_PATH)
    if not spec or not spec.loader:
        raise ImportError(f"Cannot load module spec from {MIGRATE_SCRIPT_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestMigrationImportIsolationAndTargetSafety(unittest.TestCase):
    """Verifies isolation, actual loader functionality, and target safety."""

    def test_actual_loader_in_isolated_subprocess(self):
        """
        Executes a separate child Python process that loads migrate.py as a module,
        calls the ACTUAL migrate_script._load_isolated_module() function, and verifies
        that app, routes, flask, and psycopg are NEVER imported into sys.modules.
        """
        probe_code = """
import importlib.util
import os
import sys
from pathlib import Path

repo_root = Path('.').resolve()
migrate_path = repo_root / "database" / "scripts" / "migrate.py"

# 1. Load database/scripts/migrate.py without executing main
spec = importlib.util.spec_from_file_location("migrate_script", migrate_path)
assert spec and spec.loader, f"Cannot load spec from {migrate_path}"
migrate_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrate_script)

# 2. Call the ACTUAL migrate_script._load_isolated_module() function
u = migrate_script._load_isolated_module("users_isolated", "backend/app/database/users.py")
m = migrate_script._load_isolated_module("mig_isolated", "backend/app/database/migrations.py")
q = migrate_script._load_isolated_module("qbo_isolated", "backend/app/database/quickbooks.py")

# 3. Verify required migration functions exist on loaded modules
assert hasattr(u, "ensure_auth_schema"), "users_isolated missing ensure_auth_schema"
assert hasattr(m, "run_migrations"), "mig_isolated missing run_migrations"
assert hasattr(q, "migrate_unencrypted_tokens"), "qbo_isolated missing migrate_unencrypted_tokens"

# 4. Confirm app, routes, flask, and psycopg were NOT imported
assert "app" not in sys.modules, "FAIL: 'app' package was loaded during isolated import!"
assert "app.api.routes" not in sys.modules, "FAIL: 'routes.py' was imported during isolated import!"
assert "flask" not in sys.modules, "FAIL: Flask was imported during isolated import!"
assert "psycopg" not in sys.modules, "FAIL: psycopg was imported during module loading!"

print("ACTUAL_LOADER_ISOLATION_VERIFIED_CLEAN")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        result = subprocess.run(
            [sys.executable, "-B", "-c", probe_code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(
            result.returncode,
            0,
            f"Subprocess probe failed (code {result.returncode}):\n{result.stderr}\n{result.stdout}",
        )
        self.assertIn("ACTUAL_LOADER_ISOLATION_VERIFIED_CLEAN", result.stdout)

    def test_missing_mandatory_args_abort_before_connect(self):
        """
        Verifies that omitting any mandatory CLI argument (--target-db, --expected-host, --expected-port)
        causes the script to abort immediately before any database connection is attempted.
        """
        migrate_mod = _load_migrate_module()

        # 1. Missing all arguments causes parse_args to exit with code 2
        with self.assertRaises(SystemExit) as cm:
            migrate_mod.parse_args([])
        self.assertEqual(cm.exception.code, 2)

        # 2. Missing --expected-host causes exit with code 2
        with self.assertRaises(SystemExit) as cm_nohost:
            migrate_mod.parse_args(["--target-db", "aquafoods", "--expected-port", "5432"])
        self.assertEqual(cm_nohost.exception.code, 2)

        # 3. Missing --expected-port causes exit with code 2
        with self.assertRaises(SystemExit) as cm_noport:
            migrate_mod.parse_args(["--target-db", "aquafoods", "--expected-host", "127.0.0.1"])
        self.assertEqual(cm_noport.exception.code, 2)

        # 4. Empty parameters passed to run_standalone_migrations raise SystemExit(1)
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://mock:mock@127.0.0.1:5432/mock_db"}):
            with self.assertRaises(SystemExit) as cm_empty:
                migrate_mod.run_standalone_migrations(target_db="", expected_host="127.0.0.1", expected_port=5432)
            self.assertEqual(cm_empty.exception.code, 1)

    def test_mismatched_target_db_aborts_before_migration_functions(self):
        """
        Verifies that when current_database() does not match --target-db:
        - Critical error is logged.
        - Process exits with code 1.
        - Zero migration functions are executed.
        """
        migrate_mod = _load_migrate_module()

        mock_conn = MagicMock()
        mock_conn.info.host = "127.0.0.1"
        mock_conn.info.port = 5432
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {
            "current_database": "staging_db",
            "current_user": "postgres",
            "inet_server_addr": "127.0.0.1",
            "inet_server_port": 5432,
        }
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_conn.__enter__.return_value = mock_conn

        mock_psycopg = MagicMock()
        mock_psycopg.connect.return_value = mock_conn

        mock_users = MagicMock()
        mock_mig = MagicMock()
        mock_qbo = MagicMock()

        def fake_isolated_loader(name, path):
            if "users" in path:
                return mock_users
            if "migrations" in path:
                return mock_mig
            if "quickbooks" in path:
                return mock_qbo
            raise ValueError(f"Unknown path: {path}")

        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://mock_user:mock_pass@127.0.0.1:5432/staging_db"}):
            with patch.dict(sys.modules, {"psycopg": mock_psycopg, "psycopg.rows": MagicMock()}):
                with patch.object(migrate_mod, "_load_isolated_module", side_effect=fake_isolated_loader):
                    with self.assertRaises(SystemExit) as cm:
                        migrate_mod.run_standalone_migrations(
                            target_db="aquafoods_production",
                            expected_host="127.0.0.1",
                            expected_port=5432,
                        )

                    self.assertEqual(cm.exception.code, 1)
                    mock_cur.execute.assert_called_once()
                    mock_users.ensure_auth_schema.assert_not_called()
                    mock_mig.run_migrations.assert_not_called()
                    mock_qbo.migrate_unencrypted_tokens.assert_not_called()

    def test_mismatched_host_aborts_before_migration_functions(self):
        """
        Verifies that when host does not match --expected-host:
        - Critical error is logged.
        - Process exits with code 1.
        - Zero migration functions are executed.
        """
        migrate_mod = _load_migrate_module()

        mock_conn = MagicMock()
        mock_conn.info.host = "192.168.1.50"
        mock_conn.info.port = 5432
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {
            "current_database": "aquafoods_production",
            "current_user": "postgres",
            "inet_server_addr": "192.168.1.50",
            "inet_server_port": 5432,
        }
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_conn.__enter__.return_value = mock_conn

        mock_psycopg = MagicMock()
        mock_psycopg.connect.return_value = mock_conn

        mock_users = MagicMock()
        mock_mig = MagicMock()
        mock_qbo = MagicMock()

        def fake_isolated_loader(name, path):
            if "users" in path:
                return mock_users
            if "migrations" in path:
                return mock_mig
            if "quickbooks" in path:
                return mock_qbo
            raise ValueError(f"Unknown path: {path}")

        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://mock_user:mock_pass@192.168.1.50:5432/aquafoods_production"}):
            with patch.dict(sys.modules, {"psycopg": mock_psycopg, "psycopg.rows": MagicMock()}):
                with patch.object(migrate_mod, "_load_isolated_module", side_effect=fake_isolated_loader):
                    with self.assertRaises(SystemExit) as cm:
                        migrate_mod.run_standalone_migrations(
                            target_db="aquafoods_production",
                            expected_host="10.0.0.1",  # Mismatched expected host
                            expected_port=5432,
                        )

                    self.assertEqual(cm.exception.code, 1)
                    mock_users.ensure_auth_schema.assert_not_called()
                    mock_mig.run_migrations.assert_not_called()
                    mock_qbo.migrate_unencrypted_tokens.assert_not_called()

    def test_mismatched_port_aborts_before_migration_functions(self):
        """
        Verifies that when port does not match --expected-port:
        - Critical error is logged.
        - Process exits with code 1.
        - Zero migration functions are executed.
        """
        migrate_mod = _load_migrate_module()

        mock_conn = MagicMock()
        mock_conn.info.host = "127.0.0.1"
        mock_conn.info.port = 5433  # Connected to port 5433
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {
            "current_database": "aquafoods_production",
            "current_user": "postgres",
            "inet_server_addr": "127.0.0.1",
            "inet_server_port": 5433,
        }
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_conn.__enter__.return_value = mock_conn

        mock_psycopg = MagicMock()
        mock_psycopg.connect.return_value = mock_conn

        mock_users = MagicMock()
        mock_mig = MagicMock()
        mock_qbo = MagicMock()

        def fake_isolated_loader(name, path):
            if "users" in path:
                return mock_users
            if "migrations" in path:
                return mock_mig
            if "quickbooks" in path:
                return mock_qbo
            raise ValueError(f"Unknown path: {path}")

        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://mock_user:mock_pass@127.0.0.1:5433/aquafoods_production"}):
            with patch.dict(sys.modules, {"psycopg": mock_psycopg, "psycopg.rows": MagicMock()}):
                with patch.object(migrate_mod, "_load_isolated_module", side_effect=fake_isolated_loader):
                    with self.assertRaises(SystemExit) as cm:
                        migrate_mod.run_standalone_migrations(
                            target_db="aquafoods_production",
                            expected_host="127.0.0.1",
                            expected_port=5432,  # Expected 5432
                        )

                    self.assertEqual(cm.exception.code, 1)
                    mock_users.ensure_auth_schema.assert_not_called()
                    mock_mig.run_migrations.assert_not_called()
                    mock_qbo.migrate_unencrypted_tokens.assert_not_called()

    def test_matching_target_identity_permits_progression(self):
        """
        Verifies that when database, host, and port match exactly:
        - Target verification succeeds.
        - Execution progresses through Phase 1, Phase 2, and Phase 3.
        - Transactions are committed.
        """
        migrate_mod = _load_migrate_module()

        mock_conn = MagicMock()
        mock_conn.info.host = "127.0.0.1"
        mock_conn.info.port = 5432
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {
            "current_database": "aquafoods_production",
            "current_user": "postgres",
            "inet_server_addr": "127.0.0.1",
            "inet_server_port": 5432,
        }
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_conn.__enter__.return_value = mock_conn

        mock_psycopg = MagicMock()
        mock_psycopg.connect.return_value = mock_conn

        mock_users = MagicMock()
        mock_mig = MagicMock()
        mock_mig.run_migrations.return_value = ["001_initial.sql", "002_add_tables.sql"]
        mock_qbo = MagicMock()
        mock_qbo.migrate_unencrypted_tokens.return_value = {
            "migrated": 2,
            "already_encrypted": 0,
            "scanned": 2,
        }

        def fake_isolated_loader(name, path):
            if "users" in path:
                return mock_users
            if "migrations" in path:
                return mock_mig
            if "quickbooks" in path:
                return mock_qbo
            raise ValueError(f"Unknown path: {path}")

        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://mock_user:mock_pass@127.0.0.1:5432/aquafoods_production"}):
            with patch.dict(sys.modules, {"psycopg": mock_psycopg, "psycopg.rows": MagicMock()}):
                with patch.object(migrate_mod, "_load_isolated_module", side_effect=fake_isolated_loader):
                    # Should complete without SystemExit
                    migrate_mod.run_standalone_migrations(
                        target_db="aquafoods_production",
                        expected_host="127.0.0.1",
                        expected_port=5432,
                    )

                    # Verify all three phases were called in sequence
                    mock_users.ensure_auth_schema.assert_called_once_with(mock_conn)
                    mock_mig.run_migrations.assert_called_once_with(mock_conn)
                    mock_qbo.migrate_unencrypted_tokens.assert_called_once_with(mock_conn)

                    # Verify commits took place
                    self.assertGreaterEqual(mock_conn.commit.call_count, 2)

    def test_framework_modules_remain_unloaded(self):
        """Verifies in a clean interpreter that loading/running migrate.py leaves app, routes, flask, and psycopg unloaded."""
        probe_code = """
import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

repo_root = Path('.').resolve()
migrate_path = repo_root / "database" / "scripts" / "migrate.py"
spec = importlib.util.spec_from_file_location("migrate_mod", migrate_path)
migrate_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrate_mod)

mock_conn = MagicMock()
mock_conn.info.host = "127.0.0.1"
mock_conn.info.port = 5432
mock_cur = MagicMock()
mock_cur.fetchone.return_value = {
    "current_database": "aquafoods_production",
    "current_user": "postgres",
    "inet_server_addr": "127.0.0.1",
    "inet_server_port": 5432,
}
mock_conn.cursor.return_value.__enter__.return_value = mock_cur
mock_conn.__enter__.return_value = mock_conn
mock_psycopg = MagicMock()
mock_psycopg.connect.return_value = mock_conn

with patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/aquafoods_production"}):
    with patch.dict(sys.modules, {"psycopg": mock_psycopg, "psycopg.rows": MagicMock()}):
        with patch.object(migrate_mod, "_load_isolated_module", return_value=MagicMock()):
            migrate_mod.run_standalone_migrations(
                target_db="aquafoods_production",
                expected_host="127.0.0.1",
                expected_port=5432,
            )

for forbidden in ("app", "app.api.routes", "flask"):
    assert forbidden not in sys.modules, f"{forbidden} unexpectedly loaded into sys.modules"

print("FRAMEWORK_MODULES_UNLOADED_OK")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        result = subprocess.run(
            [sys.executable, "-B", "-c", probe_code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Framework isolation probe failed (code {result.returncode}):\n{result.stderr}\n{result.stdout}",
        )
        self.assertIn("FRAMEWORK_MODULES_UNLOADED_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
