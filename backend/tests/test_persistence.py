import os
import sys

# Ensure backend root is on sys.path for direct execution and IDE test runners
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import tempfile
from typing import Any
import unittest
from unittest.mock import patch

from app.api.routes import (
    app,
    get_connection,
    initialize_database,
    load_master_data,
    refresh_runtime_data,
    save_master_data,
)
from app.services.auth import generate_token


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.created_order_ids = []
        self.client = app.test_client()
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = True
        refresh_runtime_data()

    def tearDown(self):
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = False
        if self.created_order_ids:
            conn = get_connection()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE inventory i
                        SET
                            quantity = i.quantity - m.qty_delta_sum,
                            reserved = GREATEST(0, i.reserved - m.res_delta_sum)
                        FROM (
                            SELECT
                                inventory_id,
                                SUM(
                                    CASE
                                        WHEN movement_type IN (
                                            'ORDER_APPROVAL_DEDUCTION',
                                            'ORDER_CANCELLATION_RESTORE',
                                            'ORDER_APPROVAL_RECONCILE_RESTORE',
                                            'SHIPMENT_DISPATCH_DEDUCTION',
                                            'SHIPMENT_PARTIAL_DISPATCH_DEDUCTION',
                                            'SHIPMENT_DELIVERY_DEDUCTION',
                                            'SHIPMENT_PARTIAL_DELIVERY_DEDUCTION'
                                        ) THEN quantity_delta
                                        ELSE 0
                                    END
                                ) AS qty_delta_sum,
                                SUM(
                                    CASE
                                        WHEN movement_type IN (
                                            'ORDER_APPROVAL_RESERVATION',
                                            'ORDER_CANCELLATION_RELEASE',
                                            'SHIPMENT_SHORT_CLOSE_RELEASE',
                                            'SHIPMENT_DISPATCH_DEDUCTION',
                                            'SHIPMENT_PARTIAL_DISPATCH_DEDUCTION',
                                            'SHIPMENT_DELIVERY_DEDUCTION',
                                            'SHIPMENT_PARTIAL_DELIVERY_DEDUCTION'
                                        ) THEN quantity_delta
                                        ELSE 0
                                    END
                                ) AS res_delta_sum
                            FROM inventory_movements
                            WHERE order_id = ANY(%s)
                            GROUP BY inventory_id
                        ) m
                        WHERE i.id = m.inventory_id;
                        """,
                        (self.created_order_ids,),
                    )
                    cur.execute(
                        """
                        DELETE FROM quickbooks_outbox
                        WHERE entity_type = 'INVOICE'
                          AND entity_id IN (SELECT id FROM invoices WHERE order_id = ANY(%s));
                        """,
                        (self.created_order_ids,),
                    )
                    cur.execute("UPDATE orders SET invoice_id = NULL WHERE id = ANY(%s);", (self.created_order_ids,))
                    cur.execute("DELETE FROM invoices WHERE order_id = ANY(%s);", (self.created_order_ids,))
                    cur.execute("DELETE FROM inventory_movements WHERE order_id = ANY(%s);", (self.created_order_ids,))
                    cur.execute("DELETE FROM notifications WHERE order_id = ANY(%s);", (self.created_order_ids,))
                    cur.execute("DELETE FROM shipments WHERE order_id = ANY(%s);", (self.created_order_ids,))
                    cur.execute("DELETE FROM orders WHERE id = ANY(%s);", (self.created_order_ids,))
                conn.commit()
            finally:
                conn.close()
            refresh_runtime_data()

    def test_initialize_database_loads_seed_data(self):
        data = load_master_data()
        self.assertIn('customers', data)
        self.assertIn('products', data)
        self.assertIn('orders', data)
        self.assertGreater(len(data['customers']), 0)
        self.assertGreater(len(data['products']), 0)

    def test_created_order_persists_with_unique_id(self):
        response = self.client.post('/api/orders', json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 10,
            'price': 8.4,
        })

        self.assertEqual(response.status_code, 201)
        order = response.get_json()
        self.created_order_ids.append(order['id'])
        self.assertRegex(order['id'], r'^ORD-[A-F0-9]{12}$')

        refresh_runtime_data()
        persisted_ids = [o['id'] for o in load_master_data()['orders']]
        self.assertIn(order['id'], persisted_ids)

    def test_create_order_allows_insufficient_inventory_without_reserving(self):
        from app.api import routes

        stock_before = next(
            item for item in routes.inventory
            if item['warehouse_id'] == 'WH-001' and item['product_id'] == 'PRD-002'
        )
        initial_qty = stock_before['quantity']
        initial_reserved = stock_before['reserved']

        response = self.client.post('/api/orders', json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-002',
            'warehouse_id': 'WH-001',
            'quantity': 1000,
            'price': 12.8,
            'specification': 'Test specification',
        })

        self.assertEqual(response.status_code, 201)
        order = response.get_json()
        self.created_order_ids.append(order['id'])
        self.assertEqual(order['status'], 'Pending')
        self.assertFalse(order['stock_info']['sufficient_stock'])

        stock_after = next(
            item for item in self.client.get('/api/inventory').get_json()
            if item['warehouse_id'] == 'WH-001' and item['product_id'] == 'PRD-002'
        )
        self.assertEqual(stock_after['quantity'], initial_qty)
        self.assertEqual(stock_after['reserved'], initial_reserved)

    def test_create_order_rolls_back_when_save_fails(self):
        conn: Any = get_connection()
        try:
            cnt_row: Any = conn.execute("SELECT COUNT(*) AS cnt FROM orders").fetchone()
            initial_order_count = cnt_row["cnt"] if cnt_row else 0
            stock_before: Any = conn.execute(
                "SELECT quantity, reserved FROM inventory WHERE warehouse_id = 'WH-001' AND product_id = 'PRD-001'"
            ).fetchone()
        finally:
            conn.close()

        with patch('app.api.routes.create_order_transaction', side_effect=OSError('database unavailable')):
            response = self.client.post('/api/orders', json={
                'customer_id': 'CUS-001',
                'product_id': 'PRD-001',
                'warehouse_id': 'WH-001',
                'quantity': 10,
                'price': 8.4,
            })

        self.assertEqual(response.status_code, 500)
        conn: Any = get_connection()
        try:
            cnt_after: Any = conn.execute("SELECT COUNT(*) AS cnt FROM orders").fetchone()
            after_order_count = cnt_after["cnt"] if cnt_after else 0
            stock_after: Any = conn.execute(
                "SELECT quantity, reserved FROM inventory WHERE warehouse_id = 'WH-001' AND product_id = 'PRD-001'"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(after_order_count, initial_order_count)
        self.assertIsNotNone(stock_before)
        self.assertIsNotNone(stock_after)
        self.assertEqual(stock_after['quantity'], stock_before['quantity'])
        self.assertEqual(stock_after['reserved'], stock_before['reserved'])


if __name__ == '__main__':
    unittest.main()
