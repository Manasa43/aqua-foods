import json
import os
import sys
import unittest
from uuid import uuid4

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app
from app.database.connection import connect, ensure_schema
from app.database.migrations import get_applied_migrations, run_migrations
from app.database.repository import (
    _load_inventory_movements,
    _load_invoices,
    _load_payment_allocations,
    _load_quickbooks_outbox,
    _load_quickbooks_sync_state,
    _save_customers,
    get_product_by_id,
    load_master_data,
    update_product_qbo_mapping,
)


class Phase1SchemaAndMigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(app.config)
        ensure_schema(self.conn)
        self.conn.commit()

    def tearDown(self):
        try:
            self.conn.rollback()
        except Exception:
            pass
        self.conn.close()

    def test_01_migrations_applied_and_idempotent(self):
        """Verify migrations 001 and 002 are recorded and re-running is idempotent."""
        applied = get_applied_migrations(self.conn)
        self.conn.commit()
        versions = [m['version'] for m in applied]
        self.assertIn('001', versions)
        self.assertIn('002', versions)

        second_run = run_migrations(self.conn)
        self.assertEqual(second_run, [])

    def test_02_existing_data_preserved_and_one_product_per_order_kept(self):
        """Verify existing operational records are intact and no order_items table exists."""
        data = load_master_data(app.config)
        self.assertGreaterEqual(len(data['customers']), 3)
        self.assertGreaterEqual(len(data['products']), 3)
        self.assertGreaterEqual(len(data['warehouses']), 4)
        self.assertGreaterEqual(len(data['inventory']), 6)
        self.assertGreaterEqual(len(data['orders']), 2)
        self.assertGreaterEqual(len(data['shipments']), 2)
        self.assertGreaterEqual(len(data['accounts']), 3)
        self.assertGreaterEqual(len(data['payments']), 2)

        cus1 = next(c for c in data['customers'] if c['id'] == 'CUS-001')
        self.assertEqual(cus1['name'], 'Blue Harbor Foods')

        # Ensure order_items table does NOT exist
        row = self.conn.execute(
            """
            SELECT to_regclass('public.order_items') AS tbl
            """
        ).fetchone()
        self.conn.commit()
        self.assertIsNone(row['tbl'])

    def test_03_required_tables_and_columns_exist(self):
        """Verify reconciled existing tables and all new Phase 1 structures exist."""
        expected_tables = {
            'schema_migrations',
            'customers',
            'products',
            'warehouses',
            'inventory',
            'orders',
            'shipments',
            'accounts',
            'payments',
            'attachments',
            'notifications',
            'users',
            'password_reset_tokens',
            'quickbooks_tokens',
            'invoices',
            'inventory_movements',
            'quickbooks_outbox',
            'quickbooks_sync_state',
            'payment_allocations',
        }
        rows = self.conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
        self.conn.commit()
        actual_tables = {r['tablename'] for r in rows}
        self.assertTrue(expected_tables.issubset(actual_tables))

        # Verify key approval/invoice/QBO columns exist on orders and products
        order_cols = {
            r['column_name']
            for r in self.conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'orders'"
            ).fetchall()
        }
        for col in ['approved_by', 'approved_at', 'rejected_by', 'rejected_at', 'invoice_id', 'qbo_invoice_id']:
            self.assertIn(col, order_cols)

        product_cols = {
            r['column_name']
            for r in self.conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'products'"
            ).fetchall()
        }
        self.assertIn('qbo_item_id', product_cols)
        self.assertIn('qbo_realm_id', product_cols)
        self.conn.commit()

    def test_04_loaders_for_new_tables_work(self):
        """Verify repository loaders for new tables execute cleanly."""
        self.assertIsInstance(_load_invoices(self.conn), list)
        self.assertIsInstance(_load_inventory_movements(self.conn), list)
        self.assertIsInstance(_load_quickbooks_outbox(self.conn), list)
        self.assertIsInstance(_load_quickbooks_sync_state(self.conn), list)
        self.assertIsInstance(_load_payment_allocations(self.conn), list)
        self.conn.commit()

    def test_05_non_destructive_upsert_save_preserves_other_rows(self):
        """Verify _save_customers upserts without deleting existing customers."""
        before = load_master_data(app.config)['customers']
        cus1 = next(c for c in before if c['id'] == 'CUS-001')
        _save_customers(self.conn, [cus1])
        self.conn.commit()
        after = load_master_data(app.config)['customers']
        self.assertEqual(len(after), len(before))

    def test_06_product_qbo_mapping_constraints(self):
        """Verify product QBO mapping check constraint and unique index."""
        with self.assertRaises(ValueError):
            update_product_qbo_mapping(self.conn, 'PRD-001', 'ITEM-1', None)

        prod = get_product_by_id(self.conn, 'PRD-001')
        self.assertIsNotNone(prod)
        try:
            self.conn.execute(
                "UPDATE products SET qbo_item_id = 'QBO-ITM-T1', qbo_realm_id = 'REALM-T1' WHERE id = 'PRD-001'"
            )
            with self.assertRaises(Exception):
                self.conn.execute(
                    "UPDATE products SET qbo_item_id = 'QBO-ITM-T1', qbo_realm_id = 'REALM-T1' WHERE id = 'PRD-002'"
                )
        finally:
            self.conn.rollback()

    def test_07_idempotency_constraints_and_multi_invoice_payment_allocations(self):
        """Verify invoice/outbox/movement idempotency and multi-invoice payment allocations."""
        suffix = uuid4().hex[:8].upper()
        ord1 = f"ORD-P1A-{suffix}"
        ord2 = f"ORD-P1B-{suffix}"
        inv1 = f"INV-P1A-{suffix}"
        inv2 = f"INV-P1B-{suffix}"
        pay1 = f"PAY-P1-{suffix}"
        mov1 = f"MOV-P1-{suffix}"
        obx1 = f"OBX-P1-{suffix}"
        ss1 = f"SS-P1-{suffix}"

        try:
            # Create two test orders
            for oid in (ord1, ord2):
                self.conn.execute(
                    """
                    INSERT INTO orders (id, date, unit, price, total, status, product, customer, quantity,
                                        warehouse, product_id, customer_id, warehouse_id)
                    VALUES (%s, '2026-11-12', 'kg', 10.00, 100.00, 'Approved', 'Vannamei Shrimp 21/25',
                            'Blue Harbor Foods', 10, 'Kochi Cold Store', 'PRD-001', 'CUS-001', 'WH-001')
                    """,
                    (oid,),
                )

            # Create two invoices for those orders
            self.conn.execute(
                """
                INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id,
                                      quantity, unit_price, total_amount, paid_amount, balance_due, status)
                VALUES (%s, %s, %s, 'CUS-001', 'ACC-001', 'PRD-001', 10, 10.00, 100.00, 0, 100.00, 'OPEN')
                """,
                (inv1, f"NUM-1-{suffix}", ord1),
            )
            self.conn.execute(
                """
                INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id,
                                      quantity, unit_price, total_amount, paid_amount, balance_due, status)
                VALUES (%s, %s, %s, 'CUS-001', 'ACC-001', 'PRD-001', 10, 10.00, 100.00, 0, 100.00, 'OPEN')
                """,
                (inv2, f"NUM-2-{suffix}", ord2),
            )

            # Duplicate invoice for same order_id must fail
            self.conn.execute("SAVEPOINT sp_dup_inv")
            with self.assertRaises(Exception):
                self.conn.execute(
                    """
                    INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id,
                                          quantity, unit_price, total_amount, paid_amount, balance_due, status)
                    VALUES (%s, %s, %s, 'CUS-001', 'ACC-001', 'PRD-001', 10, 10.00, 100.00, 0, 100.00, 'OPEN')
                    """,
                    (f"INV-DUP-{suffix}", f"NUM-DUP-{suffix}", ord1),
                )
            self.conn.execute("ROLLBACK TO SAVEPOINT sp_dup_inv")

            # Inventory movement idempotency_key uniqueness
            self.conn.execute(
                """
                INSERT INTO inventory_movements (id, inventory_id, warehouse_id, product_id, order_id,
                                                 movement_type, quantity_delta, quantity_before, quantity_after,
                                                 idempotency_key)
                VALUES (%s, 'INV-001', 'WH-001', 'PRD-001', %s, 'ORDER_APPROVAL_DEDUCTION', -10, 819.96, 809.96, %s)
                """,
                (mov1, ord1, f"KEY-{ord1}"),
            )
            self.conn.execute("SAVEPOINT sp_dup_mov")
            with self.assertRaises(Exception):
                self.conn.execute(
                    """
                    INSERT INTO inventory_movements (id, inventory_id, warehouse_id, product_id, order_id,
                                                     movement_type, quantity_delta, quantity_before, quantity_after,
                                                     idempotency_key)
                    VALUES (%s, 'INV-001', 'WH-001', 'PRD-001', %s, 'ORDER_APPROVAL_DEDUCTION', -10, 809.96, 799.96, %s)
                    """,
                    (f"MOV-DUP-{suffix}", ord1, f"KEY-{ord1}"),
                )
            self.conn.execute("ROLLBACK TO SAVEPOINT sp_dup_mov")

            # Outbox idempotency_key uniqueness
            self.conn.execute(
                """
                INSERT INTO quickbooks_outbox (id, job_type, entity_type, entity_id, idempotency_key, payload)
                VALUES (%s, 'CREATE_AND_SEND_INVOICE', 'INVOICE', %s, %s, %s)
                """,
                (obx1, inv1, f"OBX-KEY-{inv1}", json.dumps({"invoice_id": inv1})),
            )
            self.conn.execute("SAVEPOINT sp_dup_obx")
            with self.assertRaises(Exception):
                self.conn.execute(
                    """
                    INSERT INTO quickbooks_outbox (id, job_type, entity_type, entity_id, idempotency_key, payload)
                    VALUES (%s, 'CREATE_AND_SEND_INVOICE', 'INVOICE', %s, %s, %s)
                    """,
                    (f"OBX-DUP-{suffix}", inv1, f"OBX-KEY-{inv1}", json.dumps({"invoice_id": inv1})),
                )
            self.conn.execute("ROLLBACK TO SAVEPOINT sp_dup_obx")

            # Sync state uniqueness on (realm_id, entity_type)
            self.conn.execute(
                """
                INSERT INTO quickbooks_sync_state (id, realm_id, entity_type, last_status)
                VALUES (%s, %s, 'PAYMENT', 'IDLE')
                """,
                (ss1, f"REALM-{suffix}"),
            )
            self.conn.execute("SAVEPOINT sp_dup_ss")
            with self.assertRaises(Exception):
                self.conn.execute(
                    """
                    INSERT INTO quickbooks_sync_state (id, realm_id, entity_type, last_status)
                    VALUES (%s, %s, 'PAYMENT', 'IDLE')
                    """,
                    (f"SS-DUP-{suffix}", f"REALM-{suffix}"),
                )
            self.conn.execute("ROLLBACK TO SAVEPOINT sp_dup_ss")

            # One QuickBooks payment allocated across TWO invoices
            self.conn.execute(
                """
                INSERT INTO payments (id, date, amount, method, status, customer, reference, account_id,
                                      qbo_payment_id, qbo_realm_id, source)
                VALUES (%s, '2026-11-12', 150.00, 'QuickBooks', 'Cleared', 'Blue Harbor Foods',
                        'QBO-PAY-1', 'ACC-001', %s, %s, 'QUICKBOOKS')
                """,
                (pay1, f"QBOPAY-{suffix}", f"REALM-{suffix}"),
            )
            self.conn.execute(
                """
                INSERT INTO payment_allocations (id, payment_id, invoice_id, allocated_amount,
                                                 qbo_payment_id, qbo_realm_id)
                VALUES (%s, %s, %s, 100.00, %s, %s)
                """,
                (f"PA-1-{suffix}", pay1, inv1, f"QBOPAY-{suffix}", f"REALM-{suffix}"),
            )
            self.conn.execute(
                """
                INSERT INTO payment_allocations (id, payment_id, invoice_id, allocated_amount,
                                                 qbo_payment_id, qbo_realm_id)
                VALUES (%s, %s, %s, 50.00, %s, %s)
                """,
                (f"PA-2-{suffix}", pay1, inv2, f"QBOPAY-{suffix}", f"REALM-{suffix}"),
            )

            allocs = _load_payment_allocations(self.conn, payment_id=pay1)
            self.assertEqual(len(allocs), 2)
            self.assertAlmostEqual(sum(a['allocated_amount'] for a in allocs), 150.00)
        finally:
            self.conn.rollback()


if __name__ == '__main__':
    unittest.main()

