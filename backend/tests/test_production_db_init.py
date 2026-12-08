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
from unittest.mock import patch

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
INIT_DB_SCRIPT_PATH = REPO_ROOT / "database" / "scripts" / "init_db.py"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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

u = mod.load_isolated_module("users_iso", "backend/app/database/users.py")
m = mod.load_isolated_module("mig_iso", "backend/app/database/migrations.py")
q = mod.load_isolated_module("qbo_iso", "backend/app/database/quickbooks.py")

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
            def execute(self, sql, _params=None):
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
            def execute(self, sql, _params=None):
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
            actual_tables = {
                r["tablename"] if isinstance(r, dict) else r[0]
                for r in rows
            }
            self.assertTrue(expected_tables.issubset(actual_tables))

    def test_05_fresh_schema_full_initialization_and_rollback(self):
        """
        Verify complete fresh PostgreSQL database initialization inside a single
        rolled-back transaction on an isolated empty schema:
        - creates users, password_reset_tokens, schema_migrations, and all 17 app tables
        - creates indexes and foreign key constraints
        - seeds baseline master data non-destructively with 0 demo users
        - rolls back completely with zero DROP statements and zero impact on existing data.
        """
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            self.skipTest("DATABASE_URL not configured")

        import psycopg
        from psycopg.rows import dict_row

        init_mod = _load_init_db_module()
        users_mod = init_mod.load_isolated_module("users_iso_fresh", "backend/app/database/users.py")
        mig_mod = init_mod.load_isolated_module("mig_iso_fresh", "backend/app/database/migrations.py")

        schema_name = "_test_fresh_render_init"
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
            try:
                with patch.object(conn, "commit", return_value=None):
                    conn.execute("CREATE SCHEMA _test_fresh_render_init")
                    conn.execute("SET search_path TO _test_fresh_render_init")

                    users_mod.ensure_auth_schema(conn)
                    applied = mig_mod.run_migrations(conn)
                    seeded = init_mod.seed_initial_master_data(conn)

                    self.assertEqual(applied, ["001", "002", "003", "004", "005", "006", "007", "008"])
                    self.assertEqual(
                        seeded,
                        {"warehouses": 4, "products": 3, "customers": 3, "inventory": 6, "accounts": 3},
                    )

                    tables = {
                        r["tablename"] if isinstance(r, dict) else r[0]
                        for r in conn.execute(
                            "SELECT tablename FROM pg_tables WHERE schemaname = %s",
                            (schema_name,),
                        ).fetchall()
                    }
                    self.assertEqual(tables, expected_tables)

                    indexes = {
                        r["indexname"] if isinstance(r, dict) else r[0]
                        for r in conn.execute(
                            "SELECT indexname FROM pg_indexes WHERE schemaname = %s",
                            (schema_name,),
                        ).fetchall()
                    }
                    for expected_idx in ("idx_users_email", "idx_reset_token", "idx_orders_status", "idx_shipments_unique_order_id"):
                        self.assertIn(expected_idx, indexes)

                    fk_tables = {
                        r["table_name"] if isinstance(r, dict) else r[0]
                        for r in conn.execute(
                            """
                            SELECT table_name
                            FROM information_schema.table_constraints
                            WHERE constraint_schema = %s AND constraint_type = 'FOREIGN KEY'
                            """,
                            (schema_name,),
                        ).fetchall()
                    }
                    self.assertTrue({"password_reset_tokens", "invoices", "inventory_movements", "payment_allocations"}.issubset(fk_tables))
                    self.assertEqual(users_mod.count_admins(conn), 0)
            finally:
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
