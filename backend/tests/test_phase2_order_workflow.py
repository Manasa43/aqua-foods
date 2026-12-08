"""
Phase 2 Order and Inventory Workflow Tests.
Covers all 14 mandatory Phase 2 rules including non-reserving creation/resubmission,
transactional approval (row locks, single deduction, inventory movement, single invoice,
single QBO outbox job), insufficient stock failure, rejection without stock changes,
duplicate & concurrent approval safety, rollback on DB failure, RBAC, and preserved
auth/QuickBooks customer sync functionality.
"""

import os
import sys
import threading
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data
from app.database.users import create_user, ensure_auth_schema
from app.services.auth import hash_password


class Phase2OrderWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        cls.cleanup_order_ids = []
        cls.test_emails = [
            'p2_admin@abcseafoods.com',
            'p2_sales@abcseafoods.com',
            'p2_wh@abcseafoods.com',
        ]
        conn = get_connection()
        try:
            ensure_auth_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    'DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));',
                    (cls.test_emails,),
                )
                cur.execute(
                    'DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));',
                    (cls.test_emails,),
                )
                cur.execute('DELETE FROM users WHERE email = ANY(%s);', (cls.test_emails,))
                conn.commit()

            cls.users = {}
            for name, email, pwd, role in [
                ('Phase2 Admin', cls.test_emails[0], 'AdminPass@123', 'ADMIN'),
                ('Phase2 Sales', cls.test_emails[1], 'SalesPass@123', 'SALES_PERSON'),
                ('Phase2 Warehouse', cls.test_emails[2], 'WarehousePass@123', 'WAREHOUSE_PERSON'),
            ]:
                cls.users[role] = create_user(
                    conn,
                    name=name,
                    email=email,
                    password_hash=hash_password(pwd),
                    role=role,
                    is_active=True,
                )
        finally:
            conn.close()
        refresh_runtime_data()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_orders(cls.cleanup_order_ids)
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    'DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));',
                    (cls.test_emails,),
                )
                cur.execute(
                    'DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));',
                    (cls.test_emails,),
                )
                cur.execute('DELETE FROM users WHERE email = ANY(%s);', (cls.test_emails,))
                conn.commit()
        finally:
            conn.close()
        refresh_runtime_data()

    @classmethod
    def _cleanup_orders(cls, order_ids):
        if not order_ids:
            return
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
                    (order_ids,),
                )
                cur.execute(
                    """
                    DELETE FROM quickbooks_outbox
                    WHERE entity_type = 'INVOICE'
                      AND entity_id IN (SELECT id FROM invoices WHERE order_id = ANY(%s));
                    """,
                    (order_ids,),
                )
                cur.execute('UPDATE orders SET invoice_id = NULL WHERE id = ANY(%s);', (order_ids,))
                cur.execute('DELETE FROM invoices WHERE order_id = ANY(%s);', (order_ids,))
                cur.execute('DELETE FROM inventory_movements WHERE order_id = ANY(%s);', (order_ids,))
                cur.execute('DELETE FROM notifications WHERE order_id = ANY(%s);', (order_ids,))
                cur.execute('DELETE FROM shipments WHERE order_id = ANY(%s);', (order_ids,))
                cur.execute('DELETE FROM orders WHERE id = ANY(%s);', (order_ids,))
                conn.commit()
        finally:
            conn.close()
        order_ids.clear()
        refresh_runtime_data()

    def setUp(self):
        self.client = app.test_client()
        self.admin_headers = self._login(self.test_emails[0], 'AdminPass@123')
        self.sales_headers = self._login(self.test_emails[1], 'SalesPass@123')
        self.wh_headers = self._login(self.test_emails[2], 'WarehousePass@123')

    def _login(self, email, password):
        res = self.client.post('/api/auth/login', json={'email': email, 'password': password})
        self.assertEqual(res.status_code, 200)
        return {'Authorization': f'Bearer {res.get_json()["token"]}'}

    def _get_inventory_row(self, warehouse_id='WH-001', product_id='PRD-001'):
        conn = get_connection()
        try:
            return conn.execute(
                'SELECT * FROM inventory WHERE warehouse_id = %s AND product_id = %s LIMIT 1',
                (warehouse_id, product_id),
            ).fetchone()
        finally:
            conn.close()

    def _create_order(self, quantity=5, warehouse_id='WH-001', product_id='PRD-001', price=8.50):
        res = self.client.post(
            '/api/orders',
            headers=self.sales_headers,
            json={
                'customer_id': 'CUS-001',
                'product_id': product_id,
                'warehouse_id': warehouse_id,
                'quantity': quantity,
                'price': price,
                'specification': 'Phase 2 IQF Pack',
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        order = res.get_json()
        self.cleanup_order_ids.append(order['id'])
        return order

    def test_01_02_create_order_does_not_deduct_or_reserve_stock(self):
        """1 & 2. Creating an order starts Pending and neither deducts nor reserves stock."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')

        # Even ordering more than available creates Pending with informational notice only
        order = self._create_order(quantity=50000, warehouse_id='WH-001', product_id='PRD-001')
        self.assertEqual(order['status'], 'Pending')
        self.assertIn('stock_info', order)
        self.assertFalse(order['stock_info']['sufficient_stock'])

        inv_after = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertEqual(float(inv_after['quantity']), float(inv_before['quantity']))
        self.assertEqual(float(inv_after['reserved']), float(inv_before['reserved']))

        conn = get_connection()
        try:
            inv_count = conn.execute(
                'SELECT COUNT(*) AS cnt FROM invoices WHERE order_id = %s', (order['id'],)
            ).fetchone()['cnt']
            shp_count = conn.execute(
                'SELECT COUNT(*) AS cnt FROM shipments WHERE order_id = %s', (order['id'],)
            ).fetchone()['cnt']
            mov_count = conn.execute(
                'SELECT COUNT(*) AS cnt FROM inventory_movements WHERE order_id = %s', (order['id'],)
            ).fetchone()['cnt']
        finally:
            conn.close()
        self.assertEqual(inv_count, 0)
        self.assertEqual(shp_count, 0)
        self.assertEqual(mov_count, 0)

    def test_03_04_05_approval_reserves_stock_creates_invoice_and_outbox_job(self):
        """3, 4 & 5. Approval reserves stock (does not deduct On Hand), creates 1 invoice & 1 QBO outbox job, no shipment."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        order = self._create_order(quantity=4, warehouse_id='WH-001', product_id='PRD-001')

        res = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res.status_code, 200, res.get_json())
        approved = res.get_json()
        self.assertEqual(approved['status'], 'Approved')
        self.assertEqual(approved['approved_by'], self.users['ADMIN']['id'])
        self.assertIsNotNone(approved['approved_at'])
        self.assertIsNotNone(approved['invoice_id'])

        inv_after = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_after['quantity']), float(inv_before['quantity']), places=2)
        self.assertAlmostEqual(float(inv_after['reserved']), float(inv_before['reserved']) + 4.0, places=2)

        conn = get_connection()
        try:
            movements = conn.execute(
                'SELECT * FROM inventory_movements WHERE order_id = %s', (order['id'],)
            ).fetchall()
            invoices = conn.execute(
                'SELECT * FROM invoices WHERE order_id = %s', (order['id'],)
            ).fetchall()
            outbox_jobs = conn.execute(
                "SELECT * FROM quickbooks_outbox WHERE entity_type = 'INVOICE' AND entity_id = %s",
                (approved['invoice_id'],),
            ).fetchall()
            shipments = conn.execute(
                'SELECT * FROM shipments WHERE order_id = %s', (order['id'],)
            ).fetchall()
            notifs = conn.execute(
                "SELECT * FROM notifications WHERE order_id = %s AND type = 'ORDER_APPROVED'",
                (order['id'],),
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual(len(movements), 1)
        self.assertEqual(movements[0]['movement_type'], 'ORDER_APPROVAL_RESERVATION')
        self.assertAlmostEqual(float(movements[0]['quantity_delta']), 4.0, places=2)
        self.assertEqual(movements[0]['idempotency_key'], f'ORDER_APPROVAL_RESERVATION:{order["id"]}')

        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0]['id'], approved['invoice_id'])
        self.assertEqual(invoices[0]['status'], 'OPEN')
        self.assertEqual(invoices[0]['qbo_sync_status'], 'PENDING')
        self.assertEqual(invoices[0]['qbo_email_status'], 'NOT_SENT')
        self.assertAlmostEqual(float(invoices[0]['total_amount']), 34.0, places=2)

        self.assertEqual(len(outbox_jobs), 1)
        self.assertEqual(outbox_jobs[0]['job_type'], 'CREATE_AND_SEND_INVOICE')
        self.assertEqual(outbox_jobs[0]['status'], 'PENDING')
        self.assertEqual(outbox_jobs[0]['idempotency_key'], f'QBO_INVOICE_SYNC:{approved["invoice_id"]}')

        self.assertEqual(len(shipments), 0)
        self.assertEqual(len(notifs), 1)

    def test_06_07_insufficient_stock_prevents_approval_and_preserves_inventory(self):
        """6 & 7. Insufficient stock prevents approval and leaves inventory & DB unchanged."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-002')
        order = self._create_order(quantity=99999, warehouse_id='WH-001', product_id='PRD-002', price=12.8)

        res = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res.status_code, 400)
        self.assertIn('Insufficient available stock', res.get_json()['error'])

        inv_after = self._get_inventory_row('WH-001', 'PRD-002')
        self.assertEqual(float(inv_after['quantity']), float(inv_before['quantity']))
        self.assertEqual(float(inv_after['reserved']), float(inv_before['reserved']))

        conn = get_connection()
        try:
            row = conn.execute('SELECT status, invoice_id FROM orders WHERE id = %s', (order['id'],)).fetchone()
            inv_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM invoices WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
            mov_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM inventory_movements WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
        finally:
            conn.close()
        self.assertEqual(row['status'], 'Pending')
        self.assertIsNone(row['invoice_id'])
        self.assertEqual(inv_cnt, 0)
        self.assertEqual(mov_cnt, 0)

    def test_08_09_rejection_and_resubmission_do_not_modify_inventory(self):
        """8 & 9. Rejection leaves inventory unchanged and notifies Salesperson; resubmission returns Pending without reserving stock."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        order = self._create_order(quantity=6, warehouse_id='WH-001', product_id='PRD-001')

        res_reject = self.client.post(
            f'/api/orders/{order["id"]}/reject',
            headers=self.admin_headers,
            json={'rejection_reason': 'Adjust price per customer tier'},
        )
        self.assertEqual(res_reject.status_code, 200)
        rejected = res_reject.get_json()
        self.assertEqual(rejected['status'], 'Rejected')
        self.assertEqual(rejected['rejected_by'], self.users['ADMIN']['id'])
        self.assertIsNotNone(rejected['rejected_at'])
        self.assertEqual(rejected['rejection_reason'], 'Adjust price per customer tier')

        inv_after_reject = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertEqual(float(inv_after_reject['quantity']), float(inv_before['quantity']))
        self.assertEqual(float(inv_after_reject['reserved']), float(inv_before['reserved']))

        # Cannot approve a rejected order directly
        res_bad_approve = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res_bad_approve.status_code, 400)

        # Salesperson corrects & resubmits
        res_resubmit = self.client.patch(
            f'/api/orders/{order["id"]}/resubmit',
            headers=self.sales_headers,
            json={'quantity': 5, 'price': 8.25, 'warehouse_id': 'WH-001', 'specification': 'Revised spec'},
        )
        self.assertEqual(res_resubmit.status_code, 200)
        resubmitted = res_resubmit.get_json()
        self.assertEqual(resubmitted['status'], 'Pending')

        inv_after_resubmit = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertEqual(float(inv_after_resubmit['quantity']), float(inv_before['quantity']))
        self.assertEqual(float(inv_after_resubmit['reserved']), float(inv_before['reserved']))

    def test_10_duplicate_approval_prevented(self):
        """10. Duplicate approval of an already approved order returns 400 and does not reserve/deduct twice."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        order = self._create_order(quantity=3, warehouse_id='WH-001', product_id='PRD-001')

        res1 = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res1.status_code, 200)

        res2 = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res2.status_code, 400)

        inv_after = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_after['quantity']), float(inv_before['quantity']), places=2)
        self.assertAlmostEqual(float(inv_after['reserved']), float(inv_before['reserved']) + 3.0, places=2)

    def test_11_concurrent_approvals_prevent_double_deduction_and_overselling(self):
        """11. Concurrent approval attempts cannot reserve stock twice or oversell scarce inventory."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        order = self._create_order(quantity=5, warehouse_id='WH-001', product_id='PRD-001')

        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker():
            local_client = app.test_client()
            barrier.wait(timeout=5)
            resp = local_client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
            with lock:
                results.append(resp.status_code)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(sorted(results), [200, 400])
        inv_after = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_after['quantity']), float(inv_before['quantity']), places=2)
        self.assertAlmostEqual(float(inv_after['reserved']), float(inv_before['reserved']) + 5.0, places=2)

        conn = get_connection()
        try:
            inv_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM invoices WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
            mov_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM inventory_movements WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
        finally:
            conn.close()
        self.assertEqual(inv_cnt, 1)
        self.assertEqual(mov_cnt, 1)

        # Also verify two separate Pending orders competing for remaining available stock cannot both pass
        available_now = max(0.0, float(inv_after['quantity']) - max(0.0, float(inv_after['reserved'])))
        half_plus = round((available_now * 0.6), 2)
        order_a = self._create_order(quantity=half_plus, warehouse_id='WH-001', product_id='PRD-001')
        order_b = self._create_order(quantity=half_plus, warehouse_id='WH-001', product_id='PRD-001')

        race_barrier = threading.Barrier(2)
        race_results = []

        def approve_specific(oid):
            local_client = app.test_client()
            race_barrier.wait(timeout=5)
            resp = local_client.post(f'/api/orders/{oid}/approve', headers=self.admin_headers)
            with lock:
                race_results.append(resp.status_code)

        ta = threading.Thread(target=approve_specific, args=(order_a['id'],))
        tb = threading.Thread(target=approve_specific, args=(order_b['id'],))
        ta.start()
        tb.start()
        ta.join(timeout=10)
        tb.join(timeout=10)

        self.assertEqual(sorted(race_results), [200, 400])

    def test_12_database_failure_rolls_back_all_approval_changes(self):
        """12. Failure during approval rolls back inventory deduction, movement, invoice, outbox, and order status."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        order = self._create_order(quantity=2, warehouse_id='WH-001', product_id='PRD-001')

        real_conn = get_connection()

        class FailingOutboxConnectionProxy:
            def __init__(self, inner):
                self._inner = inner

            def execute(self, sql, params=None):
                if 'INSERT INTO quickbooks_outbox' in sql:
                    raise RuntimeError('Simulated DB failure inserting outbox')
                return self._inner.execute(sql, params)

            def commit(self):
                return self._inner.commit()

            def rollback(self):
                return self._inner.rollback()

            def close(self):
                return self._inner.close()

        proxy = FailingOutboxConnectionProxy(real_conn)
        with patch('app.api.routes.get_connection', return_value=proxy):
            res = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)

        self.assertEqual(res.status_code, 500)

        inv_after = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertEqual(float(inv_after['quantity']), float(inv_before['quantity']))

        conn = get_connection()
        try:
            row = conn.execute('SELECT status, invoice_id, approved_by FROM orders WHERE id = %s', (order['id'],)).fetchone()
            inv_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM invoices WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
            mov_cnt = conn.execute('SELECT COUNT(*) AS cnt FROM inventory_movements WHERE order_id = %s', (order['id'],)).fetchone()['cnt']
            obx_cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM quickbooks_outbox WHERE payload::text LIKE %s",
                (f'%{order["id"]}%',),
            ).fetchone()['cnt']
        finally:
            conn.close()

        self.assertEqual(row['status'], 'Pending')
        self.assertIsNone(row['invoice_id'])
        self.assertIsNone(row['approved_by'])
        self.assertEqual(inv_cnt, 0)
        self.assertEqual(mov_cnt, 0)
        self.assertEqual(obx_cnt, 0)

    def test_13_unauthorized_users_cannot_approve_or_reject_orders(self):
        """13. Unauthenticated, Salesperson, and Warehouseperson cannot approve or reject orders."""
        order = self._create_order(quantity=1)

        self.assertEqual(self.client.post(f'/api/orders/{order["id"]}/approve').status_code, 401)
        self.assertEqual(
            self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.sales_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.wh_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f'/api/orders/{order["id"]}/reject', headers=self.sales_headers, json={'reason': 'no'}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f'/api/orders/{order["id"]}/review', headers=self.wh_headers, json={'decision': 'approve'}).status_code,
            403,
        )

    def test_14_existing_auth_and_quickbooks_customer_sync_preserved(self):
        """14. Existing auth /me and QuickBooks status/customer sync routes still work."""
        me_res = self.client.get('/api/auth/me', headers=self.admin_headers)
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.get_json()['user']['role'], 'ADMIN')

        qbo_status_res = self.client.get('/api/quickbooks/status', headers=self.admin_headers)
        self.assertEqual(qbo_status_res.status_code, 200)
        self.assertIn('connected', qbo_status_res.get_json())

        # QuickBooks customer sync preserves RBAC & delegates to sync_customer_to_qbo
        self.assertEqual(
            self.client.post('/api/quickbooks/customers/CUS-001/sync', headers=self.sales_headers).status_code,
            403,
        )
        with patch('app.api.quickbooks.get_tokens', return_value={'realm_id': 'REALM-1'}), patch(
            'app.api.quickbooks.sync_customer_to_qbo',
            return_value={
                'customer_id': 'CUS-001',
                'status': 'already_synced',
                'qbo_customer_id': 'QBO-999',
                'qbo_realm_id': 'REALM-1',
            },
        ):
            sync_res = self.client.post('/api/quickbooks/customers/CUS-001/sync', headers=self.admin_headers)
        self.assertEqual(sync_res.status_code, 200)
        self.assertTrue(sync_res.get_json()['success'])
        self.assertEqual(sync_res.get_json()['data']['status'], 'already_synced')

    def test_15_missing_inventory_record_shows_available_zero_and_blocks_approval(self):
        """15. Approving an order with no matching warehouse/product inventory reports available 0.00 and stays Pending."""
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO products (id, name, unit, price, category, specification, currency, market)
                VALUES ('PRD-NOINV-TEST', 'Test Unstocked Prawns', 'kg', 10.00, 'Shrimp', 'Test spec', 'USD', 'US')
                ON CONFLICT (id) DO NOTHING
                """
            )
            conn.commit()
        finally:
            conn.close()

        try:
            order = self._create_order(quantity=25, warehouse_id='WH-001', product_id='PRD-NOINV-TEST', price=10.0)
            self.assertEqual(order['status'], 'Pending')

            res = self.client.post(f'/api/orders/{order["id"]}/approve', headers=self.admin_headers)
            self.assertEqual(res.status_code, 400)
            msg = res.get_json()['error']
            self.assertIn('Insufficient available stock', msg)
            self.assertIn('available 0.00 kg', msg)
        finally:
            conn = get_connection()
            try:
                conn.execute('DELETE FROM notifications WHERE order_id IN (SELECT id FROM orders WHERE product_id = %s)', ('PRD-NOINV-TEST',))
                conn.execute('DELETE FROM orders WHERE product_id = %s', ('PRD-NOINV-TEST',))
                conn.execute('DELETE FROM products WHERE id = %s', ('PRD-NOINV-TEST',))
                conn.commit()
            finally:
                conn.close()

    def test_16_inventory_movements_endpoint_and_cancellation_restore_lifecycle(self):
        """16. Full approval reservation, /api/inventory/movements history with RBAC, and cancellation release."""
        inv_before = self._get_inventory_row('WH-001', 'PRD-001')
        start_qty = float(inv_before['quantity'])
        start_reserved = float(inv_before['reserved'])
        order_qty = 10.0

        # 1. Place order -> Pending; On Hand & Reserved remain unchanged
        order = self._create_order(quantity=order_qty, warehouse_id='WH-001', product_id='PRD-001')
        self.assertEqual(order['status'], 'Pending')
        inv_pending = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_pending['quantity']), start_qty, places=2)
        self.assertAlmostEqual(float(inv_pending['reserved']), start_reserved, places=2)

        # 2. Approve via /review -> reserves exact quantity without deducting On Hand
        res_review = self.client.patch(
            f'/api/orders/{order["id"]}/review',
            headers=self.admin_headers,
            json={'decision': 'approve'},
        )
        self.assertEqual(res_review.status_code, 200)
        self.assertEqual(res_review.get_json()['status'], 'Approved')

        inv_after_approve = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_after_approve['quantity']), start_qty, places=2)
        self.assertAlmostEqual(float(inv_after_approve['reserved']), start_reserved + order_qty, places=2)

        # 3. Verify GET /api/inventory/movements & RBAC
        self.assertEqual(self.client.get('/api/inventory/movements').status_code, 401)
        res_mov = self.client.get(
            f'/api/inventory/movements?order_id={order["id"]}&product_id=PRD-001',
            headers=self.admin_headers,
        )
        self.assertEqual(res_mov.status_code, 200)
        movs = res_mov.get_json()['movements']
        self.assertEqual(len(movs), 1)
        self.assertEqual(movs[0]['order_id'], order['id'])
        self.assertEqual(movs[0]['product_id'], 'PRD-001')
        self.assertEqual(movs[0]['movement_type'], 'ORDER_APPROVAL_RESERVATION')
        self.assertAlmostEqual(float(movs[0]['quantity_delta']), order_qty, places=2)
        self.assertIsNotNone(movs[0]['created_at'])

        res_sales_mov = self.client.get(
            f'/api/inventory/movements?order_id={order["id"]}',
            headers=self.sales_headers,
        )
        self.assertEqual(res_sales_mov.status_code, 200)
        self.assertEqual(len(res_sales_mov.get_json()['movements']), 1)

        # 4. Cancel approved order -> reservation released without changing On Hand
        res_cancel = self.client.delete(
            f'/api/orders/{order["id"]}',
            headers=self.admin_headers,
            json={'reason': 'Customer cancelled after approval'},
        )
        self.assertEqual(res_cancel.status_code, 200)
        self.assertEqual(res_cancel.get_json()['status'], 'Cancelled')

        inv_after_cancel = self._get_inventory_row('WH-001', 'PRD-001')
        self.assertAlmostEqual(float(inv_after_cancel['quantity']), start_qty, places=2)
        self.assertAlmostEqual(float(inv_after_cancel['reserved']), start_reserved, places=2)

        res_mov_after = self.client.get(
            f'/api/inventory/movements?order_id={order["id"]}',
            headers=self.wh_headers,
        )
        self.assertEqual(res_mov_after.status_code, 200)
        types = {m['movement_type'] for m in res_mov_after.get_json()['movements']}
        self.assertEqual(types, {'ORDER_APPROVAL_RESERVATION', 'ORDER_CANCELLATION_RELEASE'})


if __name__ == '__main__':
    unittest.main()

