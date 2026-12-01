#!/usr/bin/env python3
"""
Safe, Idempotent Production PostgreSQL Initializer for AquaFoods.
==============================================================================
Initializes a fresh PostgreSQL database (such as a new Render PostgreSQL instance)
or safely verifies an existing database without executing destructive SQL:

1. Auth Schema Initialization (`ensure_auth_schema`)
   - Creates `users`, `password_reset_tokens`, and their indexes if missing.
2. Versioned Schema Migrations (`run_migrations`)
   - Acquires PostgreSQL transaction-scoped advisory lock `728491035`.
   - Applies pending SQL migrations (001 through 006) in `database/migrations/`
     and records applied versions in `schema_migrations`.
3. QuickBooks Token Encryption Migration (`migrate_unencrypted_tokens`)
   - Encrypts any plaintext QBO tokens if `QBO_TOKEN_ENCRYPTION_KEY` is set.
4. Initial Master Data Seeding (`seed_initial_master_data`)
   - Non-destructive: inserts baseline reference data (`warehouses`, `products`,
     `customers`, `inventory`, `accounts`) ONLY when each table is completely empty
     (`COUNT(*) == 0`) using `ON CONFLICT (id) DO NOTHING`.
   - Never drops tables, truncates data, deletes records, or overwrites existing rows.
   - Never creates hardcoded demo users or passwords (use `backend/create_admin.py`
     to provision administrator accounts).

Usage:
  python database/scripts/init_db.py
  python database/scripts/init_db.py --skip-seed
"""

import argparse
import importlib.util
import json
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
logger = logging.getLogger("aquafoods.init_db")

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / "backend" / ".env")

AUTH_ADVISORY_LOCK_KEY = 728491034
SEED_ADVISORY_LOCK_KEY = 728491036

INITIAL_WAREHOUSES = [
    {
        "id": "WH-001",
        "name": "Kochi Cold Store",
        "manager": "Arjun Nair",
        "capacity": "500 MT",
        "location": "Kochi, Kerala",
    },
    {
        "id": "WH-002",
        "name": "Chennai Export Hub",
        "manager": "Meera Iyer",
        "capacity": "350 MT",
        "location": "Chennai, Tamil Nadu",
    },
    {
        "id": "WH-003",
        "name": "Vizag Distribution Center",
        "manager": "Kiran Rao",
        "capacity": "300 MT",
        "location": "Visakhapatnam, Andhra Pradesh",
    },
    {
        "id": "WH-004",
        "name": "Mumbai Customer Hub",
        "manager": "Nisha Shah",
        "capacity": "250 MT",
        "location": "Mumbai, Maharashtra",
    },
]

INITIAL_PRODUCTS = [
    {
        "id": "PRD-001",
        "name": "Vannamei Shrimp 21/25",
        "unit": "kg",
        "price": 8.45,
        "category": "Frozen shrimp",
        "specification": "IQF, peeled and deveined, 1 kg packs",
        "currency": "USD",
        "market": "Gulf of Mexico",
        "updated": "2026-09-18",
        "history": json.dumps(
            [{"date": "2026-09-18", "price": 8.45, "reason": "Initial catalog price"}]
        ),
    },
    {
        "id": "PRD-002",
        "name": "Black Tiger Shrimp 16/20",
        "unit": "kg",
        "price": 12.80,
        "category": "Premium shrimp",
        "specification": "Block frozen, shell-on, 2 kg packs",
        "currency": "USD",
        "market": "Bay of Bengal",
        "updated": "2026-09-03",
        "history": json.dumps(
            [{"date": "2026-09-03", "price": 12.80, "reason": "Initial catalog price"}]
        ),
    },
    {
        "id": "PRD-003",
        "name": "Cooked Shrimp 51/60",
        "unit": "kg",
        "price": 7.95,
        "category": "Value-added",
        "specification": "Tail-off, cooked, individually frozen",
        "currency": "USD",
        "market": "Indian Ocean",
        "updated": "2026-08-28",
        "history": json.dumps(
            [{"date": "2026-08-28", "price": 7.95, "reason": "Initial catalog price"}]
        ),
    },
]

INITIAL_CUSTOMERS = [
    {
        "id": "CUS-001",
        "name": "Blue Harbor Foods",
        "email": "maya@blueharborfoods.com",
        "market": "United States",
        "contact": "Maya Thompson",
        "status": "Active",
    },
    {
        "id": "CUS-002",
        "name": "Northstar Grocers",
        "email": "ethan@northstargrocers.com",
        "market": "Canada",
        "contact": "Ethan Cole",
        "status": "Active",
    },
    {
        "id": "CUS-003",
        "name": "Coastal Plate Imports",
        "email": "sofia@coastalplate.com",
        "market": "United States",
        "contact": "Sofia Ramirez",
        "status": "On hold",
    },
]

INITIAL_INVENTORY = [
    {
        "id": "INV-001",
        "warehouse_id": "WH-001",
        "product_id": "PRD-001",
        "quantity": 820.00,
        "reserved": 0.00,
        "reorder_level": 250.00,
        "unit": "kg",
    },
    {
        "id": "INV-002",
        "warehouse_id": "WH-001",
        "product_id": "PRD-002",
        "quantity": 90.00,
        "reserved": 0.00,
        "reorder_level": 150.00,
        "unit": "kg",
    },
    {
        "id": "INV-003",
        "warehouse_id": "WH-002",
        "product_id": "PRD-001",
        "quantity": 460.00,
        "reserved": 0.00,
        "reorder_level": 250.00,
        "unit": "kg",
    },
    {
        "id": "INV-004",
        "warehouse_id": "WH-002",
        "product_id": "PRD-003",
        "quantity": 310.00,
        "reserved": 0.00,
        "reorder_level": 120.00,
        "unit": "kg",
    },
    {
        "id": "INV-005",
        "warehouse_id": "WH-003",
        "product_id": "PRD-002",
        "quantity": 210.00,
        "reserved": 0.00,
        "reorder_level": 150.00,
        "unit": "kg",
    },
    {
        "id": "INV-006",
        "warehouse_id": "WH-004",
        "product_id": "PRD-003",
        "quantity": 72.00,
        "reserved": 0.00,
        "reorder_level": 100.00,
        "unit": "kg",
    },
]

INITIAL_ACCOUNTS = [
    {
        "id": "ACC-001",
        "customer": "Blue Harbor Foods",
        "customer_id": "CUS-001",
        "invoiced": 0.00,
        "paid": 0.00,
        "balance": 0.00,
        "status": "Cleared",
        "credit_limit": 50000.00,
    },
    {
        "id": "ACC-002",
        "customer": "Northstar Grocers",
        "customer_id": "CUS-002",
        "invoiced": 0.00,
        "paid": 0.00,
        "balance": 0.00,
        "status": "Cleared",
        "credit_limit": 75000.00,
    },
    {
        "id": "ACC-003",
        "customer": "Coastal Plate Imports",
        "customer_id": "CUS-003",
        "invoiced": 0.00,
        "paid": 0.00,
        "balance": 0.00,
        "status": "Cleared",
        "credit_limit": 30000.00,
    },
]


def load_isolated_module(module_name: str, rel_path: str):
    """Load a module directly by file path without importing app.__init__ or routes.py."""
    target_path = REPO_ROOT / rel_path
    if not target_path.is_file():
        raise FileNotFoundError(f"Target module file not found: {target_path}")

    spec = importlib.util.spec_from_file_location(module_name, target_path)
    if not spec or not spec.loader:
        raise ImportError(f"Cannot load module spec for {target_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_load_isolated_module = load_isolated_module


_TABLE_COUNT_QUERIES = {
    "warehouses": "SELECT COUNT(*) AS cnt FROM warehouses",
    "products": "SELECT COUNT(*) AS cnt FROM products",
    "customers": "SELECT COUNT(*) AS cnt FROM customers",
    "inventory": "SELECT COUNT(*) AS cnt FROM inventory",
    "accounts": "SELECT COUNT(*) AS cnt FROM accounts",
}


def _table_count(connection, table_name: str) -> int:
    query = _TABLE_COUNT_QUERIES.get(table_name)
    if query is None:
        raise ValueError(f"Unsupported table for count check: {table_name}")
    row = connection.execute(query).fetchone()
    if not row:
        return 0
    val = row["cnt"] if isinstance(row, dict) else row[0]
    return int(val or 0)


def seed_initial_master_data(connection) -> Dict[str, int]:
    """
    Safely insert baseline master data ONLY when each table is completely empty.
    Never overwrites, truncates, deletes, or alters existing production rows.
    """
    inserted: Dict[str, int] = {
        "warehouses": 0,
        "products": 0,
        "customers": 0,
        "inventory": 0,
        "accounts": 0,
    }

    try:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (SEED_ADVISORY_LOCK_KEY,))

        if _table_count(connection, "warehouses") == 0:
            for w in INITIAL_WAREHOUSES:
                cur = connection.execute(
                    """
                    INSERT INTO warehouses (id, name, manager, capacity, location)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (w["id"], w["name"], w["manager"], w["capacity"], w["location"]),
                )
                inserted["warehouses"] += cur.rowcount or 0

        if _table_count(connection, "products") == 0:
            for p in INITIAL_PRODUCTS:
                cur = connection.execute(
                    """
                    INSERT INTO products
                        (id, name, unit, price, category, specification, currency, market, updated, history)
                    VALUES
                        (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        p["id"],
                        p["name"],
                        p["unit"],
                        p["price"],
                        p["category"],
                        p["specification"],
                        p["currency"],
                        p["market"],
                        p["updated"],
                        p["history"],
                    ),
                )
                inserted["products"] += cur.rowcount or 0

        if _table_count(connection, "customers") == 0:
            for c in INITIAL_CUSTOMERS:
                cur = connection.execute(
                    """
                    INSERT INTO customers (id, name, email, market, contact, status)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (c["id"], c["name"], c["email"], c["market"], c["contact"], c["status"]),
                )
                inserted["customers"] += cur.rowcount or 0

        if _table_count(connection, "inventory") == 0:
            for inv in INITIAL_INVENTORY:
                cur = connection.execute(
                    """
                    INSERT INTO inventory
                        (id, warehouse_id, product_id, quantity, reserved, reorder_level, unit)
                    VALUES
                        (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        inv["id"],
                        inv["warehouse_id"],
                        inv["product_id"],
                        inv["quantity"],
                        inv["reserved"],
                        inv["reorder_level"],
                        inv["unit"],
                    ),
                )
                inserted["inventory"] += cur.rowcount or 0

        if _table_count(connection, "accounts") == 0:
            for acc in INITIAL_ACCOUNTS:
                cur = connection.execute(
                    """
                    INSERT INTO accounts
                        (id, customer, customer_id, invoiced, paid, balance, status, credit_limit)
                    VALUES
                        (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        acc["id"],
                        acc["customer"],
                        acc["customer_id"],
                        acc["invoiced"],
                        acc["paid"],
                        acc["balance"],
                        acc["status"],
                        acc["credit_limit"],
                    ),
                )
                inserted["accounts"] += cur.rowcount or 0

        connection.commit()
        return inserted
    except Exception:
        connection.rollback()
        raise


def initialize_production_database(
    database_url: Optional[str] = None,
    skip_seed: bool = False,
) -> Dict[str, Any]:
    """
    Run full safe, idempotent schema initialization + optional empty-table master data seed.
    """
    resolved_url = (database_url or os.getenv("DATABASE_URL") or "").strip()
    if not resolved_url:
        raise RuntimeError("DATABASE_URL is not configured in the environment.")

    import psycopg
    from psycopg.rows import dict_row

    users_mod = load_isolated_module("users_isolated", "backend/app/database/users.py")
    mig_mod = load_isolated_module("migrations_isolated", "backend/app/database/migrations.py")
    qbo_mod = load_isolated_module("quickbooks_isolated", "backend/app/database/quickbooks.py")

    with psycopg.connect(resolved_url, row_factory=dict_row) as conn:
        identity = conn.execute(
            "SELECT current_database() AS db_name, current_user AS db_user;"
        ).fetchone()
        if identity:
            db_name = identity["db_name"] if isinstance(identity, dict) else identity[0]
            db_user = identity["db_user"] if isinstance(identity, dict) else identity[1]
            logger.info("Connected to PostgreSQL database '%s' as '%s'.", db_name, db_user)

        # Phase 1: Auth schema (users, password_reset_tokens, indexes) under advisory lock
        logger.info("Phase 1: Ensuring authentication schema...")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_ADVISORY_LOCK_KEY,))
        users_mod.ensure_auth_schema(conn)

        # Phase 2: Versioned schema migrations (001 through 006)
        logger.info("Phase 2: Applying pending versioned SQL migrations...")
        newly_applied = mig_mod.run_migrations(conn)
        logger.info(
            "Phase 2 complete: %d migration(s) applied (%s).",
            len(newly_applied),
            ", ".join(newly_applied) if newly_applied else "already up to date",
        )

        # Phase 3: QBO token encryption migration (if key configured)
        logger.info("Phase 3: Checking QuickBooks token encryption...")
        token_summary = qbo_mod.migrate_unencrypted_tokens(conn)

        # Phase 4: Initial master data seed (only if tables are empty)
        seeded_counts: Dict[str, int] = {}
        if skip_seed:
            logger.info("Phase 4: Master data seeding skipped (--skip-seed).")
        else:
            logger.info("Phase 4: Checking initial master data (empty tables only)...")
            seeded_counts = seed_initial_master_data(conn)
            logger.info("Phase 4 complete: seeded counts=%s", seeded_counts)

        # Verify active admin count (informational only; never creates hardcoded users)
        admin_count = users_mod.count_admins(conn)
        if admin_count == 0:
            logger.warning(
                "No active ADMIN user exists yet. Create one securely using: "
                "python backend/create_admin.py --name \"<Name>\" --email \"<email>\" --password \"<password>\""
            )

        return {
            "migrations_applied": newly_applied,
            "token_migration": token_summary,
            "seeded_counts": seeded_counts,
            "admin_count": admin_count,
        }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Safe, idempotent AquaFoods PostgreSQL initializer for production / Render."
    )
    parser.add_argument(
        "--skip-seed",
        action="store_true",
        help="Apply auth schema and SQL migrations without inserting initial master data.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    try:
        initialize_production_database(skip_seed=args.skip_seed)
        logger.info("Database initialization finished successfully.")
        return 0
    except Exception as exc:
        logger.critical("Database initialization failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
