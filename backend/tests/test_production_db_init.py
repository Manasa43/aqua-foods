"""
Tests for Safe Production PostgreSQL Database Initialization (`database/scripts/init_db.py`).
Verifies:
1. Isolated loading without importing Flask, app, or routes.py.
2. Fresh empty table seeding inserts baseline master data non-destructively (ON CONFLICT DO NOTHING)
   and never creates hardcoded demo users or passwords.
3. Non-empty production tables are left completely untouched (0 inserts, 0 updates, 0 deletes).
4. Live non-destructive execution against PostgreSQL confirms all required tables exist
   and re-running init_db.py is idempotent.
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
INIT_DB_SCRIPT_PATH = REPO_ROOT / "database" / "scripts" / "init_db.py"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv
load_dotenv(BACKEND_DIR / ".env")


def _load_init_db_module():
    spec = importlib.util.spec_from_file_location("init_db_mod", INIT_DB_SCRIPT_PATH)
    if not spec or not spec.loader:
        raise ImportError(f"Cannot load spec from {INIT_DB_SCRIPT_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestProductionDatabaseInit(unittest.TestCase):
    def test_01_isolated_import_without_flask_or_routes(self):
        """Verify init_db.py loads isolated database modules without importing app/flask/routes."""
        probe_code = """
import importlib.util
import sys
from pathlib import Path

repo_root = Path('.').resolve()
init_path = repo_root / "database" / "scripts" / "init_db.py"
spec = importlib.util.spec_from_file_location("init_db_isolated", init_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

u = mod._load_isolated_module("users_iso", "backend/app/database/users.py")
m = mod._load_isolated_module("mig_iso", "backend/app/database/migrations.py")
q = mod._load_isolated_module("qbo_iso", "backend/app/database/quickbooks.py")

assert hasattr(u, "ensure_auth_schema")
assert hasattr(m, "run_migrations")
assert hasattr(q, "migrate_unencrypted_tokens")
assert "app" not in sys.modules
assert "app.api.routes" not in sys.modules
assert "flask" not in sys.modules
print("INIT_DB_ISOLATION_OK")
"""
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        res = subprocess.run(
            [sys.executable, "-B", "-c", probe_code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"Probe failed:\n{res.stderr}\n{res.stdout}")
        self.assertIn("INIT_DB_ISOLATION_OK", res.stdout)

    def test_02_seed_empty_tables_non_destructive_and_no_hardcoded_users(self):
        """Verify fresh empty database seeds initial master data with ON CONFLICT DO NOTHING and zero users."""
        init_mod = _load_init_db_module()
        executed_sql = []

        class FakeCursor:
            def __init__(self, rowcount=1, fetch_val=None):
                self.rowcount = rowcount
                self._fetch_val = fetch_val

            def fetchone(self):
                return self._fetch_val

        class FakeConnection:
            def execute(self, sql, params=None):
                executed_sql.append(sql.strip())
                if sql.strip().startswith("SELECT COUNT(*)"):
                    return FakeCursor(rowcount=1, fetch_val={"cnt": 0})
                return FakeCursor(rowcount=1)

            def commit(self):
                pass

            def rollback(self):
                pass

        counts = init_mod.seed_initial_master_data(FakeConnection())
        self.assertEqual(counts["warehouses"], len(init_mod.INITIAL_WAREHOUSES))
        self.assertEqual(counts["products"], len(init_mod.INITIAL_PRODUCTS))
        self.assertEqual(counts["customers"], len(init_mod.INITIAL_CUSTOMERS))
        self.assertEqual(counts["inventory"], len(init_mod.INITIAL_INVENTORY))
        self.assertEqual(counts["accounts"], len(init_mod.INITIAL_ACCOUNTS))

        # Ensure zero destructive SQL and zero hardcoded user inserts
        joined = "\n".join(executed_sql).upper()
        for forbidden in ("DROP ", "TRUNCATE ", "DELETE ", "INSERT INTO USERS", "PASSWORD"):
            self.assertNotIn(forbidden, joined)

        # Every INSERT must use ON CONFLICT (id) DO NOTHING
        insert_stmts = [s for s in executed_sql if s.upper().startswith("INSERT INTO")]
        self.assertGreater(len(insert_stmts), 0)
        for stmt in insert_stmts:
            self.assertIn("ON CONFLICT (ID) DO NOTHING", stmt.upper())

    def test_03_seed_skips_non_empty_tables(self):
        """Verify existing production data is never overwritten or appended to when tables have rows."""
        init_mod = _load_init_db_module()
        executed_sql = []

        class FakeCursor:
            def __init__(self, fetch_val=None):
                self._fetch_val = fetch_val
                self.rowcount = 0

            def fetchone(self):
                return self._fetch_val

        class FakeConnection:
            def execute(self, sql, params=None):
                executed_sql.append(sql.strip())
                if sql.strip().startswith("SELECT COUNT(*)"):
                    return FakeCursor(fetch_val={"cnt": 5})
                return FakeCursor()

            def commit(self):
                pass

            def rollback(self):
                pass

        counts = init_mod.seed_initial_master_data(FakeConnection())
        self.assertEqual(counts, {"warehouses": 0, "products": 0, "customers": 0, "inventory": 0, "accounts": 0})
        insert_stmts = [s for s in executed_sql if s.upper().startswith("INSERT INTO")]
        self.assertEqual(insert_stmts, [])

    def test_04_live_idempotent_run_and_all_required_tables_present(self):
        """
        Execute init_db.py safely against PostgreSQL and verify:
        - exits 0
        - applies 0 new migrations (if already migrated) and seeds 0 rows into non-empty tables
        - users and all 19 core tables exist without dropping/modifying data.
        """
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            self.skipTest("DATABASE_URL not configured")

        init_mod = _load_init_db_module()
        summary = init_mod.initialize_production_database(database_url=database_url)
        self.assertEqual(summary["migrations_applied"], [])
        self.assertEqual(
            summary["seeded_counts"],
            {"warehouses": 0, "products": 0, "customers": 0, "inventory": 0, "accounts": 0},
        )

        import psycopg
        from psycopg.rows import dict_row

        expected_tables = {
            "schema_migrations",
            "users",
            "password_reset_tokens",
            "customers",
            "products",
            "warehouses",
            "inventory",
            "orders",
            "shipments",
            "accounts",
            "invoices",
            "payments",
            "payment_allocations",
            "inventory_movements",
            "quickbooks_outbox",
            "quickbooks_sync_state",
            "attachments",
            "notifications",
            "quickbooks_tokens",
            "app_data",
        }
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            ).fetchall()
            actual_tables = {r["tablename"] for r in rows}
            self.assertTrue(expected_tables.issubset(actual_tables))


if __name__ == "__main__":
    unittest.main()
