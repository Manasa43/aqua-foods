"""
Phase 3 Shipment Workflow Tests.
Covers all mandatory Phase 3 rules:
- Manual shipment creation ONLY (Admin approval does NOT create shipments)
- Role-based authorization (WAREHOUSE_PERSON only for create/update/advance; ADMIN/SALES 403; unauth 401)
- Approved-only creation (Pending/Rejected/missing rejected)
- Duplicate shipment prevention (including concurrent creation race & partial unique index)
- Preservation of historical duplicate records for legacy order ORD-152C48A96DDC
- Strict 5-stage sequence: Ordered -> Packed -> In Transit -> Out for Delivery -> Delivered
- Rejection of stage skipping, backwards transitions, invalid stage names, and updates to Delivered shipments
- Complete separation between orders.status (stays Approved) and shipments.status
"""

import os
import sys
import threading
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data
from app.database.users import create_user, ensure_auth_schema
from app.services.auth import hash_password


class Phase3ShipmentWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        cls.cleanup_order_ids = []
        cls.test_emails = [
            'p3_admin@abcseafoods.com',
            'p3_sales@abcseafoods.com',
            'p3_wh@abcseafoods.com',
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
                ('Phase3 Admin', cls.test_emails[0], 'AdminPass@123', 'ADMIN'),
                ('Phase3 Sales', cls.test_emails[1], 'SalesPass@123', 'SALES_PERSON'),
                ('Phase3 Warehouse', cls.test_emails[2], 'WarehousePass@123', 'WAREHOUSE_PERSON'),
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
                    SET quantity = i.quantity - m.delta_sum
                    FROM (
                        SELECT inventory_id, SUM(quantity_delta) AS delta_sum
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
        return {'Authorization': f"Bearer {res.get_json()['token']}"}

    def _create_order(self, quantity=5.0, approve=False, reject=False):
        res = self.client.post(
            '/api/orders',
            headers=self.sales_headers,
            json={
                'customer_id': 'CUS-001',
                'product_id': 'PRD-001',
                'warehouse_id': 'WH-001',
                'quantity': quantity,
                'price': 8.5,
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        order = res.get_json()
        Phase3ShipmentWorkflowTests.cleanup_order_ids.append(order['id'])

        if approve:
            app_res = self.client.post(
                f"/api/orders/{order['id']}/approve",
                headers=self.admin_headers,
            )
            self.assertEqual(app_res.status_code, 200, app_res.get_json())
            app_body = app_res.get_json()
            order = app_body.get('order', app_body)
        elif reject:
            rej_res = self.client.post(
                f"/api/orders/{order['id']}/reject",
                headers=self.admin_headers,
                json={'reason': 'Phase 3 test rejection'},
            )
            self.assertEqual(rej_res.status_code, 200, rej_res.get_json())
            order = rej_res.get_json()

        return order

    def _db_shipment_count(self, order_id):
        conn = get_connection()
        try:
            return conn.execute(
                'SELECT COUNT(*) AS cnt FROM shipments WHERE order_id = %s;',
                (order_id,),
            ).fetchone()['cnt']
        finally:
            conn.close()

    def _db_order_status(self, order_id):
        conn = get_connection()
        try:
            return conn.execute(
                'SELECT status FROM orders WHERE id = %s;',
                (order_id,),
            ).fetchone()['status']
        finally:
            conn.close()

    def _db_shipment_row(self, shipment_id):
        conn = get_connection()
        try:
            return conn.execute(
                'SELECT * FROM shipments WHERE id = %s;',
                (shipment_id,),
            ).fetchone()
        finally:
            conn.close()

    # 1. Manual shipment creation: Admin approval does NOT auto-create shipment
    def test_01_admin_approval_does_not_create_shipment(self):
        order = self._create_order(quantity=3.0, approve=True)
        self.assertEqual(order['status'], 'Approved')
        self.assertEqual(self._db_shipment_count(order['id']), 0)

    # 2. Unauthenticated requests blocked (401)
    def test_02_unauthenticated_shipment_endpoints_return_401(self):
        order = self._create_order(quantity=2.0, approve=True)
        res_create = self.client.post('/api/shipments', json={'order_id': order['id']})
        self.assertEqual(res_create.status_code, 401)

        # Create one shipment validly so we can test PATCH / advance unauthenticated
        ship_res = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id']},
        )
        self.assertEqual(ship_res.status_code, 201)
        ship_id = ship_res.get_json()['id']

        self.assertEqual(
            self.client.patch(f'/api/shipments/{ship_id}', json={'status': 'Packed'}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(f'/api/shipments/{ship_id}/advance', json={}).status_code,
            401,
        )

    # 3. Only WAREHOUSE_PERSON can create/update/advance (ADMIN & SALES get 403)
    def test_03_only_warehouse_person_authorized_for_shipment_mutations(self):
        order = self._create_order(quantity=2.0, approve=True)
        for headers in (self.admin_headers, self.sales_headers):
            res = self.client.post(
                '/api/shipments',
                headers=headers,
                json={'order_id': order['id'], 'carrier': 'Blocked Carrier'},
            )
            self.assertEqual(res.status_code, 403)
        self.assertEqual(self._db_shipment_count(order['id']), 0)

        # Warehouse creates validly
        res_wh = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id'], 'carrier': 'Valid Carrier'},
        )
        self.assertEqual(res_wh.status_code, 201)
        ship_id = res_wh.get_json()['id']

        for headers in (self.admin_headers, self.sales_headers):
            self.assertEqual(
                self.client.patch(
                    f'/api/shipments/{ship_id}',
                    headers=headers,
                    json={'status': 'Packed'},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    f'/api/shipments/{ship_id}/advance',
                    headers=headers,
                    json={},
                ).status_code,
                403,
            )

    # 4 & 5. Pending and Rejected orders cannot have shipments created
    def test_04_cannot_create_shipment_for_pending_or_rejected_orders(self):
        pending_order = self._create_order(quantity=2.0, approve=False)
        res_pending = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': pending_order['id']},
        )
        self.assertEqual(res_pending.status_code, 400)
        self.assertIn('Only approved orders', res_pending.get_json()['error'])
        self.assertEqual(self._db_shipment_count(pending_order['id']), 0)

        rejected_order = self._create_order(quantity=2.0, reject=True)
        res_rejected = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': rejected_order['id']},
        )
        self.assertEqual(res_rejected.status_code, 400)
        self.assertIn('Only approved orders', res_rejected.get_json()['error'])
        self.assertEqual(self._db_shipment_count(rejected_order['id']), 0)

    # 6. Warehouseperson creates manual shipment -> starts at Ordered with full metadata
    def test_05_manual_shipment_creation_starts_at_ordered_with_metadata(self):
        order = self._create_order(quantity=4.0, approve=True)
        res = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={
                'order_id': order['id'],
                'carrier': 'BlueDart ColdChain',
                'tracking_number': 'BDCC-100200',
                'eta': '2026-11-25',
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        shipment = res.get_json()
        self.assertEqual(shipment['status'], 'Ordered')
        self.assertEqual(shipment['order_id'], order['id'])
        self.assertEqual(shipment['customer'], order['customer'])
        self.assertEqual(shipment['warehouse'], order['warehouse'])
        self.assertEqual(shipment['warehouse_id'], order['warehouse_id'])
        self.assertEqual(shipment['carrier'], 'BlueDart ColdChain')
        self.assertEqual(shipment['tracking_number'], 'BDCC-100200')
        self.assertEqual(shipment['eta'], '2026-11-25')
        self.assertEqual(shipment['created_by'], self.users['WAREHOUSE_PERSON']['id'])
        self.assertTrue(shipment['created_at'])
        self.assertGreaterEqual(len(shipment.get('events', [])), 1)

        db_row = self._db_shipment_row(shipment['id'])
        self.assertEqual(db_row['status'], 'Ordered')
        self.assertEqual(db_row['created_by'], self.users['WAREHOUSE_PERSON']['id'])
        self.assertEqual(self._db_order_status(order['id']), 'Approved')

    # 7. Reject creating a shipment directly at non-Ordered initial stage
    def test_06_creation_rejects_non_ordered_initial_status(self):
        order = self._create_order(quantity=2.0, approve=True)
        for bad_status in ('Packed', 'In Transit', 'Out for Delivery', 'Delivered'):
            res = self.client.post(
                '/api/shipments',
                headers=self.wh_headers,
                json={'order_id': order['id'], 'status': bad_status},
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn('Ordered', res.get_json()['error'])
        self.assertEqual(self._db_shipment_count(order['id']), 0)

    # 8. Duplicate shipment creation rejected for same order
    def test_07_duplicate_shipment_creation_rejected(self):
        order = self._create_order(quantity=2.0, approve=True)
        first = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id'], 'carrier': 'First Carrier'},
        )
        self.assertEqual(first.status_code, 201)

        second = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id'], 'carrier': 'Duplicate Carrier'},
        )
        self.assertEqual(second.status_code, 400)
        self.assertIn('already been staged', second.get_json()['error'])
        self.assertEqual(self._db_shipment_count(order['id']), 1)

    # 9. Historical legacy duplicate shipments on ORD-152C48A96DDC remain untouched and preserved
    def test_08_historical_duplicates_preserved_and_further_duplicates_blocked(self):
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT id, status FROM shipments WHERE order_id = 'ORD-152C48A96DDC' ORDER BY id;"
            ).fetchall()
            idx_row = conn.execute(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'shipments' AND indexname = 'idx_shipments_unique_order_id';"
            ).fetchone()
        finally:
            conn.close()

        self.assertIsNotNone(idx_row)
        self.assertEqual(
            [r['id'] for r in rows],
            ['SHP-2026-003', 'SHP-2026-004', 'SHP-2026-005', 'SHP-2026-006'],
        )

        # Attempting to add a 5th shipment onto ORD-152C48A96DDC fails cleanly
        res = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': 'ORD-152C48A96DDC', 'carrier': 'Test Duplicate'},
        )
        self.assertEqual(res.status_code, 400)

    # 10 & 15. Exact 5-stage sequence + Order status stays Approved even when Delivered
    def test_09_exact_five_stage_sequence_preserves_order_approved_status(self):
        order = self._create_order(quantity=6.0, approve=True)
        create_res = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={
                'order_id': order['id'],
                'carrier': 'SnowMan Logistics',
                'tracking_number': 'SNM-887766',
                'eta': '2026-11-30',
            },
        )
        self.assertEqual(create_res.status_code, 201)
        shipment_id = create_res.get_json()['id']
        self.assertEqual(create_res.get_json()['status'], 'Ordered')

        # Advance step-by-step using /advance and PATCH
        expected_steps = [
            ('Packed', 'advance'),
            ('In Transit', 'patch'),
            ('Out for Delivery', 'advance'),
            ('Delivered', 'patch'),
        ]
        for expected_stage, method in expected_steps:
            if method == 'advance':
                res = self.client.post(
                    f'/api/shipments/{shipment_id}/advance',
                    headers=self.wh_headers,
                    json={'event_title': f'Reached {expected_stage}'},
                )
            else:
                res = self.client.patch(
                    f'/api/shipments/{shipment_id}',
                    headers=self.wh_headers,
                    json={'status': expected_stage, 'event_title': f'Reached {expected_stage}'},
                )
            self.assertEqual(res.status_code, 200, res.get_json())
            self.assertEqual(res.get_json()['status'], expected_stage)
            self.assertEqual(self._db_order_status(order['id']), 'Approved')

        # Final Delivered checks
        db_ship = self._db_shipment_row(shipment_id)
        self.assertEqual(db_ship['status'], 'Delivered')
        self.assertEqual(self._db_order_status(order['id']), 'Approved')

        details_res = self.client.get(
            f"/api/orders/{order['id']}/details",
            headers=self.admin_headers,
        )
        self.assertEqual(details_res.status_code, 200)
        details = details_res.get_json()
        self.assertEqual(details['order']['status'], 'Approved')
        self.assertEqual(len(details['shipments']), 1)
        self.assertEqual(details['shipments'][0]['status'], 'Delivered')

    # 11. Skipping stages must be rejected
    def test_10_cannot_skip_stages(self):
        order = self._create_order(quantity=2.0, approve=True)
        ship_id = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id']},
        ).get_json()['id']

        for illegal_jump in ('In Transit', 'Out for Delivery', 'Delivered'):
            res = self.client.patch(
                f'/api/shipments/{ship_id}',
                headers=self.wh_headers,
                json={'status': illegal_jump},
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn('Packed', res.get_json()['error'])
            self.assertEqual(self._db_shipment_row(ship_id)['status'], 'Ordered')

        # Advance validly to Packed, then try skipping Out for Delivery / Delivered
        self.assertEqual(
            self.client.post(f'/api/shipments/{ship_id}/advance', headers=self.wh_headers, json={}).status_code,
            200,
        )
        for illegal_jump in ('Out for Delivery', 'Delivered'):
            res = self.client.patch(
                f'/api/shipments/{ship_id}',
                headers=self.wh_headers,
                json={'status': illegal_jump},
            )
            self.assertEqual(res.status_code, 400)
            self.assertEqual(self._db_shipment_row(ship_id)['status'], 'Packed')

    # 12. Moving backwards must be rejected
    def test_11_cannot_move_backwards(self):
        order = self._create_order(quantity=2.0, approve=True)
        ship_id = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id']},
        ).get_json()['id']

        # Move to Packed then In Transit
        self.assertEqual(
            self.client.post(f'/api/shipments/{ship_id}/advance', headers=self.wh_headers, json={}).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f'/api/shipments/{ship_id}/advance', headers=self.wh_headers, json={}).status_code,
            200,
        )

        for backward_stage in ('Ordered', 'Packed'):
            res = self.client.patch(
                f'/api/shipments/{ship_id}',
                headers=self.wh_headers,
                json={'status': backward_stage},
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn('backwards', res.get_json()['error'])
            self.assertEqual(self._db_shipment_row(ship_id)['status'], 'In Transit')

    # 13. Non-canonical / legacy misspelling rejected on updates
    def test_12_invalid_or_misspelled_stage_names_rejected(self):
        order = self._create_order(quantity=2.0, approve=True)
        ship_id = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id']},
        ).get_json()['id']
        self.client.post(f'/api/shipments/{ship_id}/advance', headers=self.wh_headers, json={})

        for invalid_name in ('In transit', 'Completed', 'Shipped', 'ordered'):
            res = self.client.patch(
                f'/api/shipments/{ship_id}',
                headers=self.wh_headers,
                json={'status': invalid_name},
            )
            self.assertEqual(res.status_code, 400)
            self.assertEqual(self._db_shipment_row(ship_id)['status'], 'Packed')

    # 14. Delivered shipments are terminal and immutable
    def test_13_delivered_shipment_cannot_be_modified_or_advanced(self):
        order = self._create_order(quantity=2.0, approve=True)
        ship_id = self.client.post(
            '/api/shipments',
            headers=self.wh_headers,
            json={'order_id': order['id'], 'carrier': 'Frozen Express'},
        ).get_json()['id']

        for _ in range(4):
            adv = self.client.post(f'/api/shipments/{ship_id}/advance', headers=self.wh_headers, json={})
            self.assertEqual(adv.status_code, 200)
        self.assertEqual(self._db_shipment_row(ship_id)['status'], 'Delivered')

        # Advancing past Delivered -> 400
        res_adv_past = self.client.post(
            f'/api/shipments/{ship_id}/advance',
            headers=self.wh_headers,
            json={},
        )
        self.assertEqual(res_adv_past.status_code, 400)
        self.assertIn('Delivered', res_adv_past.get_json()['error'])

        # Reverting from Delivered -> 400
        res_revert = self.client.patch(
            f'/api/shipments/{ship_id}',
            headers=self.wh_headers,
            json={'status': 'Out for Delivery'},
        )
        self.assertEqual(res_revert.status_code, 400)

        # Even metadata edit once Delivered -> 400
        res_meta = self.client.patch(
            f'/api/shipments/{ship_id}',
            headers=self.wh_headers,
            json={'carrier': 'Tampered Carrier'},
        )
        self.assertEqual(res_meta.status_code, 400)
        self.assertEqual(self._db_shipment_row(ship_id)['carrier'], 'Frozen Express')
        self.assertEqual(self._db_order_status(order['id']), 'Approved')

    # 16. Concurrent duplicate shipment creation race protection
    def test_14_concurrent_shipment_creation_allows_strictly_one(self):
        order = self._create_order(quantity=2.0, approve=True)
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker():
            local_client = app.test_client()
            barrier.wait()
            res = local_client.post(
                '/api/shipments',
                headers=self.wh_headers,
                json={'order_id': order['id'], 'carrier': 'Race Carrier'},
            )
            with lock:
                results.append(res.status_code)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(self._db_shipment_count(order['id']), 1)


if __name__ == '__main__':
    unittest.main()
