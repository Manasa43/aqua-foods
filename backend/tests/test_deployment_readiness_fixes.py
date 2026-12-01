"""
Automated Test Suite for Phase 7 Step 7.5 Deployment-Readiness Fixes.
==============================================================================
Validates:
1. routes.py does not run migrations or connect to PostgreSQL at import time.
2. qbo_worker.py does not import routes.py, connect to PostgreSQL, or run
   migrations on import or during CLI argument checking (--help).
3. Critical GET endpoints (customers, products, warehouses, attachments)
   query PostgreSQL directly via repository loaders rather than stale in-memory lists.
4. load_master_data() and save_master_data() do not execute ensure_schema().
==============================================================================
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


class TestDeploymentReadinessFixes(unittest.TestCase):
    """Test suite covering the 5 deployment-readiness fixes."""

    def test_routes_import_zero_migrations_and_side_effects(self):
        """
        Executes a separate child process to verify that importing app.api.routes
        does NOT call initialize_database() or connect to PostgreSQL when
        AUTO_MIGRATE is not set.
        """
        probe_code = """
import os
import sys

# Ensure AUTO_MIGRATE is not enabled
os.environ.pop("AUTO_MIGRATE", None)
sys.path.insert(0, "backend")

# Intercept connect_direct to ensure zero connections are attempted on import
import app.database.connection as conn_mod
def fail_if_connect(*args, **kwargs):
    raise AssertionError("connect_direct was called on import!")
conn_mod.connect_direct = fail_if_connect

from app.api.routes import app, initialize_database
assert app is not None, "app failed to instantiate"
print("ROUTES_IMPORT_ZERO_SIDE_EFFECTS_CLEAN")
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
            f"Routes import failed (code {result.returncode}):\n{result.stderr}\n{result.stdout}",
        )
        self.assertIn("ROUTES_IMPORT_ZERO_SIDE_EFFECTS_CLEAN", result.stdout)

    def test_qbo_worker_import_and_help_zero_database_side_effects(self):
        """
        Executes a separate child process to verify that importing qbo_worker
        and running qbo_worker.py --help does NOT connect to PostgreSQL or run migrations.
        """
        probe_code = """
import os
import sys
sys.path.insert(0, "backend")

# Intercept connect to ensure zero connections are attempted on import
import app.database.connection as conn_mod
def fail_if_connect(*args, **kwargs):
    raise AssertionError("connect was called during worker import or arg parsing!")
conn_mod.connect = fail_if_connect
conn_mod.connect_direct = fail_if_connect

import qbo_worker
assert hasattr(qbo_worker, "main"), "qbo_worker missing main"
print("WORKER_IMPORT_ZERO_SIDE_EFFECTS_CLEAN")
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
            f"Worker import failed (code {result.returncode}):\n{result.stderr}\n{result.stdout}",
        )
        self.assertIn("WORKER_IMPORT_ZERO_SIDE_EFFECTS_CLEAN", result.stdout)

        # Also test that running `qbo_worker.py --help` exits cleanly with code 0
        help_result = subprocess.run(
            [sys.executable, "-B", "backend/qbo_worker.py", "--help"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_result.returncode, 0, f"--help failed: {help_result.stderr}")
        self.assertIn("AquaFoods QuickBooks Outbox & Payment Worker", help_result.stdout)

    def test_repository_load_and_save_master_data_no_ensure_schema(self):
        """
        Verifies that load_master_data and save_master_data do not invoke ensure_schema.
        """
        sys.path.insert(0, str(BACKEND_DIR))
        from app.database import repository

        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = MagicMock()

        with patch("app.database.repository.connect", return_value=mock_conn):
            with patch("app.database.repository.ensure_schema") as mock_ensure:
                with patch("app.database.repository._load_customers", return_value=[]):
                    with patch("app.database.repository._load_products", return_value=[]):
                        with patch("app.database.repository._load_inventory", return_value=[]):
                                with patch("app.database.repository._load_warehouses", return_value=[]):
                                    with patch("app.database.repository._load_orders", return_value=[]):
                                        with patch("app.database.repository._load_shipments", return_value=[]):
                                            with patch("app.database.repository._load_accounts", return_value=[]):
                                                with patch("app.database.repository._load_invoices", return_value=[]):
                                                    with patch("app.database.repository._load_payments", return_value=[]):
                                                        with patch("app.database.repository._load_attachments", return_value=[]):
                                                            with patch("app.database.repository._load_notifications", return_value=[]):
                                                                repository.load_master_data({})
                                                                mock_ensure.assert_not_called()

        with patch("app.database.repository.connect", return_value=mock_conn):
            with patch("app.database.repository.ensure_schema") as mock_ensure:
                with patch("app.database.repository._save_customers"):
                    with patch("app.database.repository._save_products"):
                        with patch("app.database.repository._save_inventory"):
                                with patch("app.database.repository._save_warehouses"):
                                    with patch("app.database.repository._save_orders"):
                                        with patch("app.database.repository._save_shipments"):
                                            with patch("app.database.repository._save_accounts"):
                                                with patch("app.database.repository._save_payments"):
                                                    with patch("app.database.repository._save_attachments"):
                                                        repository.save_master_data({}, {})
                                                        mock_ensure.assert_not_called()

    def test_critical_endpoints_query_database_directly(self):
        """
        Verifies that /api/customers, /api/products, /api/warehouses,
        and /api/attachments query PostgreSQL directly via their repository loaders
        rather than returning stale in-memory global lists.
        """
        sys.path.insert(0, str(BACKEND_DIR))
        from app.api.routes import app
        import app.api.routes as routes_mod

        # Set stale in-memory data
        routes_mod.customers = [{"id": "stale_cust_1", "name": "Stale Customer"}]
        routes_mod.products = [{"id": "stale_prod_1", "name": "Stale Product"}]
        routes_mod.warehouses = [{"id": "stale_wh_1", "name": "Stale Warehouse"}]
        routes_mod.attachments = [{"id": "stale_att_1", "file_name": "stale.pdf"}]

        # Fresh data in PostgreSQL
        fresh_customers = [{"id": "fresh_cust_1", "name": "Fresh Customer", "qbo_customer_id": "QBO-100"}]
        fresh_products = [{"id": "fresh_prod_1", "name": "Fresh Product", "qbo_item_id": "ITEM-50"}]
        fresh_warehouses = [{"id": "fresh_wh_1", "name": "Fresh Warehouse"}]
        fresh_attachments = [{"id": "fresh_att_1", "file_name": "fresh.pdf"}]

        mock_conn = MagicMock()

        # Mock authentication helper so requests are authorized
        mock_user = {"id": "test_user_id", "email": "admin@example.com", "role": "ADMIN"}

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            with patch("app.services.auth.get_authenticated_user", return_value=mock_user):
                with patch("app.services.auth.decode_token", return_value={"sub": "test_user_id", "role": "ADMIN"}):
                    with patch("app.api.routes._load_customers", return_value=fresh_customers):
                        with patch("app.api.routes._load_products", return_value=fresh_products):
                            with patch("app.api.routes._load_warehouses", return_value=fresh_warehouses):
                                with patch("app.api.routes._load_attachments", return_value=fresh_attachments):
                                    client = app.test_client()
                                    headers = {"Authorization": "Bearer mock_valid_token"}

                                    # 1. /api/customers
                                    res_cust = client.get("/api/customers", headers=headers)
                                    self.assertEqual(res_cust.status_code, 200)
                                    self.assertEqual(res_cust.json, fresh_customers)
                                    self.assertNotEqual(res_cust.json, routes_mod.customers)

                                    # 2. /api/products
                                    res_prod = client.get("/api/products", headers=headers)
                                    self.assertEqual(res_prod.status_code, 200)
                                    self.assertEqual(res_prod.json, fresh_products)
                                    self.assertNotEqual(res_prod.json, routes_mod.products)

                                    # 3. /api/warehouses
                                    res_wh = client.get("/api/warehouses", headers=headers)
                                    self.assertEqual(res_wh.status_code, 200)
                                    self.assertEqual(res_wh.json, fresh_warehouses)
                                    self.assertNotEqual(res_wh.json, routes_mod.warehouses)

                                    # 4. /api/attachments
                                    res_att = client.get("/api/attachments", headers=headers)
                                    self.assertEqual(res_att.status_code, 200)
                                    self.assertEqual(res_att.json, fresh_attachments)
                                    self.assertNotEqual(res_att.json, routes_mod.attachments)

    def test_production_rejects_auto_migrate_true(self):
        """
        Verifies that running in production (APP_ENV=production) with AUTO_MIGRATE=true
        immediately aborts startup with a critical security error and non-zero exit.
        """
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        env["APP_ENV"] = "production"
        env["AUTO_MIGRATE"] = "true"

        cmd = [sys.executable, "-B", "-c", "from app.api.routes import app"]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertNotEqual(res.returncode, 0, "Production must not exit 0 with AUTO_MIGRATE=true")
        self.assertIn("SECURITY FATAL: AUTO_MIGRATE is strictly prohibited in production", res.stderr)

    def test_production_rejects_auto_migrate_numeric_one(self):
        """
        Verifies that running in production (FLASK_ENV=production) with AUTO_MIGRATE=1
        immediately aborts startup with a critical security error.
        """
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        env["FLASK_ENV"] = "production"
        env["AUTO_MIGRATE"] = "1"

        cmd = [sys.executable, "-B", "-c", "from app.api.routes import app"]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertNotEqual(res.returncode, 0, "Production must not exit 0 with AUTO_MIGRATE=1")
        self.assertIn("SECURITY FATAL: AUTO_MIGRATE is strictly prohibited in production", res.stderr)

    def test_production_rejects_auto_migrate_yes(self):
        """
        Verifies that running in production (ENVIRONMENT=production) with AUTO_MIGRATE=yes / YES
        immediately aborts startup with a critical security error.
        """
        for val in ("yes", "YES"):
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = "backend"
            env["ENVIRONMENT"] = "production"
            env["AUTO_MIGRATE"] = val

            cmd = [sys.executable, "-B", "-c", "from app.api.routes import app"]
            res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

            self.assertNotEqual(res.returncode, 0, f"Production must not exit 0 with AUTO_MIGRATE={val}")
            self.assertIn("SECURITY FATAL: AUTO_MIGRATE is strictly prohibited in production", res.stderr)

    def test_production_allows_startup_when_auto_migrate_disabled(self):
        """
        Verifies that running in production with AUTO_MIGRATE=false (or unset)
        starts cleanly without executing migrations or connecting to PostgreSQL.
        """
        probe_code = """
import os
import sys

# In production without auto_migrate, ensure zero database connections on import
import app.database.connection as conn_mod
conn_mod.connect_direct = lambda *a, **k: (_ for _ in ()).throw(AssertionError("connect_direct called!"))

from app.api.routes import app
assert app is not None
print("PROD_STARTUP_SAFE_CLEAN")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        env["APP_ENV"] = "production"
        env["AUTO_MIGRATE"] = "false"

        cmd = [sys.executable, "-B", "-c", probe_code]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertEqual(res.returncode, 0, f"Production startup failed:\n{res.stderr}")
        self.assertIn("PROD_STARTUP_SAFE_CLEAN", res.stdout)

    def test_development_retains_auto_migrate_behavior(self):
        """
        Verifies that in non-production (development), setting AUTO_MIGRATE=true
        retains the existing behavior and invokes initialize_database and refresh_runtime_data.
        """
        probe_code = """
import os
import sys
from unittest.mock import MagicMock

# Intercept psycopg sockets before application load
import psycopg
import psycopg_pool

call_log = []
mock_conn = MagicMock()
mock_cur = MagicMock()
mock_cur.fetchall.return_value = []
mock_cur.fetchone.return_value = None
mock_conn.cursor.return_value.__enter__.return_value = mock_cur
mock_conn.__enter__.return_value = mock_conn

psycopg.connect = lambda *a, **k: call_log.append("psycopg.connect") or mock_conn

mock_pool = MagicMock()
mock_pool.connection.return_value.__enter__.return_value = mock_conn
psycopg_pool.ConnectionPool = lambda *a, **k: call_log.append("psycopg_pool.ConnectionPool") or mock_pool

from app.api.routes import app
assert "psycopg.connect" in call_log, "initialize_database() did not connect"
assert "psycopg_pool.ConnectionPool" in call_log, "refresh_runtime_data() did not load data"
print("DEV_AUTO_MIGRATE_SUCCESS_VERIFIED")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        env["APP_ENV"] = "development"
        env["AUTO_MIGRATE"] = "true"

        cmd = [sys.executable, "-B", "-c", probe_code]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertEqual(res.returncode, 0, f"Development auto-migrate failed:\n{res.stderr}")
        self.assertIn("DEV_AUTO_MIGRATE_SUCCESS_VERIFIED", res.stdout)

    def test_development_omits_auto_migrate_when_not_requested(self):
        """
        Verifies that in development without AUTO_MIGRATE (or AUTO_MIGRATE=false),
        automatic migrations are skipped on import.
        """
        probe_code = """
import os
import sys

import app.database.connection as conn_mod
conn_mod.connect_direct = lambda *a, **k: (_ for _ in ()).throw(AssertionError("connect_direct called!"))

from app.api.routes import app
assert app is not None
print("DEV_STARTUP_SAFE_CLEAN")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        env["APP_ENV"] = "development"
        env["AUTO_MIGRATE"] = "false"

        cmd = [sys.executable, "-B", "-c", probe_code]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertEqual(res.returncode, 0, f"Development startup failed:\n{res.stderr}")
        self.assertIn("DEV_STARTUP_SAFE_CLEAN", res.stdout)

    def test_missing_environment_rejects_auto_migrate_true(self):
        """
        Verifies that when environment flags are missing/unspecified,
        setting AUTO_MIGRATE=true fails closed with a critical security error.
        """
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        for var in ("APP_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV"):
            env.pop(var, None)
        env["AUTO_MIGRATE"] = "true"

        cmd = [sys.executable, "-B", "-c", "from app.api.routes import app"]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertNotEqual(res.returncode, 0, "Missing environment must not exit 0 with AUTO_MIGRATE=true")
        self.assertIn("SECURITY FATAL: AUTO_MIGRATE is permitted only in an explicitly configured development environment", res.stderr)
        self.assertIn("missing or unspecified", res.stderr)

    def test_missing_environment_allows_startup_when_auto_migrate_disabled(self):
        """
        Verifies that when environment flags are missing/unspecified,
        setting AUTO_MIGRATE=false (or leaving unset) allows normal clean startup.
        """
        probe_code = """
import os
import sys

import app.database.connection as conn_mod
conn_mod.connect_direct = lambda *a, **k: (_ for _ in ()).throw(AssertionError("connect_direct called!"))

from app.api.routes import app
assert app is not None
print("MISSING_ENV_STARTUP_SAFE_CLEAN")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        for var in ("APP_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV"):
            env.pop(var, None)
        env["AUTO_MIGRATE"] = "false"

        cmd = [sys.executable, "-B", "-c", probe_code]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertEqual(res.returncode, 0, f"Missing environment startup failed:\n{res.stderr}")
        self.assertIn("MISSING_ENV_STARTUP_SAFE_CLEAN", res.stdout)

    def test_unrecognized_environment_rejects_auto_migrate_true(self):
        """
        Verifies that when environment is set to an unrecognized value (e.g. staging),
        setting AUTO_MIGRATE=true fails closed with a critical security error.
        """
        for unrec_env in ("staging", "qa", "custom"):
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = "backend"
            for var in ("FLASK_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV"):
                env.pop(var, None)
            env["APP_ENV"] = unrec_env
            env["AUTO_MIGRATE"] = "true"

            cmd = [sys.executable, "-B", "-c", "from app.api.routes import app"]
            res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

            self.assertNotEqual(res.returncode, 0, f"Unrecognized env '{unrec_env}' must not exit 0 with AUTO_MIGRATE=true")
            self.assertIn("SECURITY FATAL: AUTO_MIGRATE is permitted only in an explicitly configured development environment", res.stderr)
            self.assertIn("unrecognized or not permitted", res.stderr)

    def test_unrecognized_environment_allows_startup_when_auto_migrate_disabled(self):
        """
        Verifies that when environment is set to an unrecognized value (e.g. staging),
        setting AUTO_MIGRATE=false allows normal clean startup without database calls.
        """
        probe_code = """
import os
import sys

import app.database.connection as conn_mod
conn_mod.connect_direct = lambda *a, **k: (_ for _ in ()).throw(AssertionError("connect_direct called!"))

from app.api.routes import app
assert app is not None
print("UNRECOGNIZED_ENV_STARTUP_SAFE_CLEAN")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = "backend"
        for var in ("FLASK_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV"):
            env.pop(var, None)
        env["APP_ENV"] = "staging"
        env["AUTO_MIGRATE"] = "false"

        cmd = [sys.executable, "-B", "-c", probe_code]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)

        self.assertEqual(res.returncode, 0, f"Unrecognized environment startup failed:\n{res.stderr}")
        self.assertIn("UNRECOGNIZED_ENV_STARTUP_SAFE_CLEAN", res.stdout)


if __name__ == "__main__":
    unittest.main()
