import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.database.connection import connect, ensure_schema
from app.database.repository import (
    _load_customers,
    _save_customers,
    load_master_data,
    update_customer_qbo_mapping,
    set_customer_qbo_mapping,
    get_customer_by_id,
    get_customer_by_qbo_id,
)
from app.api import routes
from app.api.routes import app, refresh_runtime_data, sync_runtime_customer_qbo_id, persist_runtime_data


class CustomerStage1Tests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(app.config)
        ensure_schema(self.conn)
        self.conn.commit()

    def tearDown(self):
        # Reset CUS-001 mapping to None and commit cleanly
        try:
            self.conn.execute(
                "UPDATE customers SET qbo_customer_id = NULL, qbo_realm_id = NULL WHERE id = 'CUS-001'"
            )
            self.conn.commit()
        except Exception:
            pass
        finally:
            self.conn.close()

    def test_01_schema_has_qbo_columns_and_index(self):
        """Verify qbo_customer_id and qbo_realm_id columns exist in customers table."""
        cursor = self.conn.execute(
            """
            SELECT column_name, data_type 
            FROM information_schema.columns 
            WHERE table_name = 'customers'
            """
        )
        cols = {row['column_name']: row['data_type'] for row in cursor.fetchall()}
        self.conn.commit()

        self.assertIn('qbo_customer_id', cols)
        self.assertIn('qbo_realm_id', cols)
        self.assertIn('id', cols)
        self.assertIn('name', cols)
        self.assertIn('email', cols)

        # Check index
        idx_cur = self.conn.execute(
            """
            SELECT indexname 
            FROM pg_indexes 
            WHERE tablename = 'customers' AND indexname = 'idx_customers_qbo_id'
            """
        )
        idx_row = idx_cur.fetchone()
        self.conn.commit()
        self.assertIsNotNone(idx_row, "Index idx_customers_qbo_id should exist")

    def test_02_existing_customers_preserved(self):
        """Verify existing 3 customer records are preserved with all attributes intact."""
        loaded = _load_customers(self.conn)
        self.conn.commit()
        self.assertGreaterEqual(len(loaded), 3)

        by_id = {c['id']: c for c in loaded}
        self.assertIn('CUS-001', by_id)
        self.assertIn('CUS-002', by_id)
        self.assertIn('CUS-003', by_id)

        cus1 = by_id['CUS-001']
        self.assertEqual(cus1['name'], 'Blue Harbor Foods')
        self.assertEqual(cus1['email'], 'maya@blueharborfoods.com')
        self.assertIn('qbo_customer_id', cus1)
        self.assertIn('qbo_realm_id', cus1)

    def test_03_update_and_get_customer_qbo_mapping(self):
        """Verify update_customer_qbo_mapping updates mapping and get_customer helpers retrieve it."""
        test_realm = 'test_realm_12345'
        test_qbo_id = 'QBO_CUS_TEST_99'

        # Update mapping
        updated = update_customer_qbo_mapping(self.conn, 'CUS-001', test_qbo_id, test_realm)
        self.conn.commit()
        self.assertTrue(updated)

        # Retrieve by id
        record = get_customer_by_id(self.conn, 'CUS-001')
        self.conn.commit()
        assert record is not None
        self.assertIsNotNone(record)
        self.assertEqual(record['qbo_customer_id'], test_qbo_id)
        self.assertEqual(record['qbo_realm_id'], test_realm)
        self.assertEqual(record['name'], 'Blue Harbor Foods')

        # Retrieve by QBO id
        by_qbo = get_customer_by_qbo_id(self.conn, test_qbo_id, test_realm)
        self.conn.commit()
        assert by_qbo is not None
        self.assertIsNotNone(by_qbo)
        self.assertEqual(by_qbo['id'], 'CUS-001')

        # Test non-existent customer
        non_existent = update_customer_qbo_mapping(self.conn, 'NON-EXISTENT-ID', '123', test_realm)
        self.conn.commit()
        self.assertFalse(non_existent)

    def test_04_save_and_load_persistence(self):
        """Verify _save_customers and load_master_data persist qbo_customer_id without data loss."""
        test_realm = 'test_realm_persistence'
        test_qbo_id = 'QBO_PERSIST_001'

        current_customers = _load_customers(self.conn)
        for c in current_customers:
            if c['id'] == 'CUS-001':
                c['qbo_customer_id'] = test_qbo_id
                c['qbo_realm_id'] = test_realm

        # Save to database
        _save_customers(self.conn, current_customers)
        self.conn.commit()

        # Reload from database
        reloaded = _load_customers(self.conn)
        self.conn.commit()
        cus1 = next((c for c in reloaded if c['id'] == 'CUS-001'), None)
        self.assertIsNotNone(cus1)
        self.assertEqual(cus1['qbo_customer_id'], test_qbo_id)
        self.assertEqual(cus1['qbo_realm_id'], test_realm)
        self.assertEqual(cus1['name'], 'Blue Harbor Foods')

    def test_05_runtime_in_memory_sync(self):
        """Verify sync_runtime_customer_qbo_id updates the active in-memory customer list."""
        self.conn.commit()
        self.conn.close()

        refresh_runtime_data()
        test_realm = 'test_realm_runtime'
        test_qbo_id = 'QBO_RT_001'

        synced = sync_runtime_customer_qbo_id('CUS-001', test_qbo_id, test_realm)
        self.assertTrue(synced)

        rt_cus1 = next((c for c in routes.customers if c['id'] == 'CUS-001'), None)
        self.assertIsNotNone(rt_cus1)
        self.assertEqual(rt_cus1.get('qbo_customer_id'), test_qbo_id)
        self.assertEqual(rt_cus1.get('qbo_realm_id'), test_realm)

        # Test non-existent id
        self.assertFalse(sync_runtime_customer_qbo_id('DOES_NOT_EXIST', '123', 'realm_xyz'))

        # Test partial assignment error
        with self.assertRaises(ValueError):
            sync_runtime_customer_qbo_id('CUS-001', '123', None)

        with self.assertRaises(ValueError):
            sync_runtime_customer_qbo_id('CUS-001', None, 'realm_xyz')

        # Reopen self.conn for tearDown
        self.conn = connect(app.config)

    def test_06_database_constraint_and_unique_index(self):
        """Verify check_qbo_mapping constraint and idx_customers_qbo_realm_customer unique composite index."""
        # 1. Partial population fails at repository level
        with self.assertRaises(ValueError):
            update_customer_qbo_mapping(self.conn, 'CUS-001', 'qbo_only', None)

        # 2. Duplicate composite (qbo_realm_id, qbo_customer_id) fails at database level
        update_customer_qbo_mapping(self.conn, 'CUS-001', 'SHARED_QBO_ID', 'SHARED_REALM')
        self.conn.commit()

        with self.assertRaises(Exception):
            update_customer_qbo_mapping(self.conn, 'CUS-002', 'SHARED_QBO_ID', 'SHARED_REALM')
            self.conn.commit()
        self.conn.rollback()


if __name__ == '__main__':
    unittest.main()
