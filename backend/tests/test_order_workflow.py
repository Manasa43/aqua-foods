"""
End-to-End Workflow Verification Tests for ABC Seafoods:
1. Salesperson creates order -> Admin reviews -> Admin approves -> Warehouse fulfills -> Shipment tracked
2. Admin rejects order with reason -> Salesperson receives notification -> Salesperson corrects & resubmits -> Admin approves
3. RBAC & scope verification: no duplicate orders, no duplicate shipments, proper role checks
"""

import json
import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data, orders, shipments
from app.database.users import ensure_auth_schema, create_user
from app.services.auth import hash_password


class OrderWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        conn = get_connection()
        cls.cleanup_order_ids = []
        cls.cleanup_shipment_ids = []

        try:
            ensure_auth_schema(conn)
            # Create dedicated test users for the workflow test
            test_users = [
                ("WF Admin", "wf_admin@abcseafoods.com", "AdminPass@123", "ADMIN"),
                ("WF Sales", "wf_sales@abcseafoods.com", "SalesPass@123", "SALES_PERSON"),
                ("WF Warehouse", "wf_wh@abcseafoods.com", "WarehousePass@123", "WAREHOUSE_PERSON"),
            ]
            with conn.cursor() as cur:
                emails = [u[1] for u in test_users]
                cur.execute("DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));", (emails,))
                cur.execute("DELETE FROM users WHERE email = ANY(%s);", (emails,))
                conn.commit()

            cls.user_ids = {}
            for name, email, pwd, role in test_users:
                u = create_user(
                    conn,
                    name=name,
                    email=email,
                    password_hash=hash_password(pwd),
                    role=role,
                    is_active=True,
                )
                if u is None:
                    raise RuntimeError(f"Failed to create test user {email}")
                cls.user_ids[role] = u['id']
        finally:
            conn.close()

        refresh_runtime_data()

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                emails = [
                    "wf_admin@abcseafoods.com",
                    "wf_sales@abcseafoods.com",
                    "wf_wh@abcseafoods.com",
                ]
                cur.execute("DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));", (emails,))
                cur.execute("DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));", (emails,))
                cur.execute("DELETE FROM users WHERE email = ANY(%s);", (emails,))
                if cls.cleanup_shipment_ids:
                    cur.execute("DELETE FROM shipments WHERE id = ANY(%s);", (cls.cleanup_shipment_ids,))
                if cls.cleanup_order_ids:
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
                        (cls.cleanup_order_ids,),
                    )
                    cur.execute(
                        """
                        DELETE FROM quickbooks_outbox
                        WHERE entity_type = 'INVOICE'
                          AND entity_id IN (SELECT id FROM invoices WHERE order_id = ANY(%s));
                        """,
                        (cls.cleanup_order_ids,),
                    )
                    cur.execute("UPDATE orders SET invoice_id = NULL WHERE id = ANY(%s);", (cls.cleanup_order_ids,))
                    cur.execute("DELETE FROM invoices WHERE order_id = ANY(%s);", (cls.cleanup_order_ids,))
                    cur.execute("DELETE FROM inventory_movements WHERE order_id = ANY(%s);", (cls.cleanup_order_ids,))
                    cur.execute("DELETE FROM shipments WHERE order_id = ANY(%s);", (cls.cleanup_order_ids,))
                    cur.execute("DELETE FROM notifications WHERE order_id = ANY(%s);", (cls.cleanup_order_ids,))
                    cur.execute("DELETE FROM orders WHERE id = ANY(%s);", (cls.cleanup_order_ids,))
                conn.commit()
        finally:
            conn.close()
        refresh_runtime_data()

    def setUp(self):
        self.client = app.test_client()

        # Login tokens
        res_admin = self.client.post('/api/auth/login', json={'email': 'wf_admin@abcseafoods.com', 'password': 'AdminPass@123'})
        self.admin_headers = {'Authorization': f'Bearer {res_admin.get_json()["token"]}'}

        res_sales = self.client.post('/api/auth/login', json={'email': 'wf_sales@abcseafoods.com', 'password': 'SalesPass@123'})
        self.sales_headers = {'Authorization': f'Bearer {res_sales.get_json()["token"]}'}

        res_wh = self.client.post('/api/auth/login', json={'email': 'wf_wh@abcseafoods.com', 'password': 'WarehousePass@123'})
        self.wh_headers = {'Authorization': f'Bearer {res_wh.get_json()["token"]}'}

    def test_full_approval_and_shipment_workflow(self):
        """
        Salesperson creates order -> Pending status & saved with creator ->
        Admin reviews & approves -> Warehouse stages shipment -> Tracking updated in DB ->
        Duplicate shipment prevented.
        """
        # Step 1: Salesperson creates order
        res_create = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 15,
            'price': 8.50,
            'specification': 'IQF export grade A'
        })
        self.assertEqual(res_create.status_code, 201)
        created_order = res_create.get_json()
        order_id = created_order['id']
        OrderWorkflowTests.cleanup_order_ids.append(order_id)

        self.assertEqual(created_order['status'], 'Pending')
        self.assertEqual(created_order['created_by'], self.user_ids['SALES_PERSON'])
        self.assertIsNone(created_order.get('rejection_reason'))

        # Verify order in master data
        res_master = self.client.get('/api/master-data', headers=self.admin_headers)
        master_orders = res_master.get_json()['orders']
        persisted = next((o for o in master_orders if o['id'] == order_id), None)
        if persisted is None:
            self.fail(f"Expected order {order_id} in master data")
        self.assertEqual(persisted['status'], 'Pending')
        self.assertEqual(persisted['created_by'], self.user_ids['SALES_PERSON'])

        # Warehouse cannot stage unapproved order
        res_fail_shipment = self.client.post('/api/shipments', headers=self.wh_headers, json={
            'order_id': order_id,
            'carrier': 'BlueWave Express',
            'tracking_number': 'BW-999001'
        })
        self.assertEqual(res_fail_shipment.status_code, 400)
        self.assertIn('Only approved orders', res_fail_shipment.get_json()['error'])

        # Step 2: Admin reviews and approves order
        res_approve = self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)
        self.assertEqual(res_approve.status_code, 200)
        approved_order = res_approve.get_json()
        self.assertEqual(approved_order['status'], 'Approved')
        self.assertTrue(any(h.get('status') == 'Approved' for h in approved_order.get('status_history', [])))

        # Step 3: Warehouse stages shipment for approved order
        res_shipment = self.client.post('/api/shipments', headers=self.wh_headers, json={
            'order_id': order_id,
            'carrier': 'ColdChain Logistics',
            'tracking_number': 'CCL-554433',
            'eta': '2026-11-10'
        })
        self.assertEqual(res_shipment.status_code, 201)
        shipment_data = res_shipment.get_json()
        shipment_id = shipment_data['id']
        OrderWorkflowTests.cleanup_shipment_ids.append(shipment_id)

        self.assertEqual(shipment_data['order_id'], order_id)
        self.assertEqual(shipment_data['carrier'], 'ColdChain Logistics')
        self.assertEqual(shipment_data['tracking_number'], 'CCL-554433')
        self.assertEqual(shipment_data['status'], 'Ordered')
        self.assertEqual(shipment_data['product'], 'Vannamei Shrimp 21/25')
        self.assertEqual(shipment_data['quantity'], 15.0)

        # Step 4: Prevent duplicate shipment creation for same order
        res_dup = self.client.post('/api/shipments', headers=self.wh_headers, json={
            'order_id': order_id,
            'carrier': 'Another Carrier'
        })
        self.assertEqual(res_dup.status_code, 400)
        self.assertIn('already been staged', res_dup.get_json()['error'])

        # Step 5: Advance shipment Ordered -> Packed -> In Transit
        res_pack = self.client.patch(f'/api/shipments/{shipment_id}', headers=self.wh_headers, json={
            'status': 'Packed',
            'event_title': 'Packed at Kochi Cold Store'
        })
        self.assertEqual(res_pack.status_code, 200)
        self.assertEqual(res_pack.get_json()['status'], 'Packed')

        res_update = self.client.patch(f'/api/shipments/{shipment_id}', headers=self.wh_headers, json={
            'status': 'In Transit',
            'event_title': 'Departed Kochi Cold Store'
        })
        self.assertEqual(res_update.status_code, 200)
        self.assertEqual(res_update.get_json()['status'], 'In Transit')

        # Verify persistence of latest shipment status
        refresh_runtime_data()
        all_shipments = self.client.get('/api/shipments', headers=self.wh_headers).get_json()
        persisted_shipment = next((s for s in all_shipments if s['id'] == shipment_id), None)
        if persisted_shipment is None:
            self.fail(f"Expected shipment {shipment_id} in /api/shipments")
        self.assertEqual(persisted_shipment['status'], 'In Transit')

    def test_rejection_notification_and_resubmission_workflow(self):
        """
        Salesperson creates order -> Admin rejects with required reason ->
        Salesperson receives persistent notification -> Order not eligible for warehouse ->
        Salesperson corrects fields and resubmits -> Order returns to Pending review ->
        Admin reviews again and approves.
        """
        # Step 1: Salesperson creates order
        res_create = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-002',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-002',
            'quantity': 20,
            'price': 6.00, # intentionally low price
            'specification': 'Standard grade'
        })
        self.assertEqual(res_create.status_code, 201)
        order = res_create.get_json()
        order_id = order['id']
        OrderWorkflowTests.cleanup_order_ids.append(order_id)

        # Step 2: Admin rejects order with reason
        rejection_reason = "Price USD 6.00 is below the minimum margin threshold of USD 8.00/kg"
        res_reject = self.client.patch(f'/api/orders/{order_id}/review', headers=self.admin_headers, json={
            'decision': 'reject',
            'rejection_reason': rejection_reason
        })
        self.assertEqual(res_reject.status_code, 200)
        rejected_order = res_reject.get_json()
        self.assertEqual(rejected_order['status'], 'Rejected')
        self.assertEqual(rejected_order['rejection_reason'], rejection_reason)
        self.assertTrue(any(h.get('status') == 'Rejected' for h in rejected_order.get('status_history', [])))

        # Rejected order must NOT be eligible for shipment
        res_ship = self.client.post('/api/shipments', headers=self.wh_headers, json={
            'order_id': order_id
        })
        self.assertEqual(res_ship.status_code, 400)
        self.assertIn('Only approved orders', res_ship.get_json()['error'])

        # Step 3: Salesperson fetches notifications and verifies rejection notification
        res_notif = self.client.get('/api/notifications', headers=self.sales_headers)
        self.assertEqual(res_notif.status_code, 200)
        notifs = res_notif.get_json()
        my_notif = next((n for n in notifs if n.get('order_id') == order_id), None)
        if my_notif is None:
            self.fail(f"Expected rejection notification for order {order_id}")
        self.assertEqual(my_notif['message'], rejection_reason)
        self.assertFalse(my_notif['is_read'])

        # Step 4: Salesperson corrects price to USD 8.40 and resubmits order
        res_resubmit = self.client.patch(f'/api/orders/{order_id}/resubmit', headers=self.sales_headers, json={
            'quantity': 20,
            'price': 8.40,
            'warehouse_id': 'WH-002',
            'specification': 'Corrected export spec'
        })
        self.assertEqual(res_resubmit.status_code, 200)
        resubmitted_order = res_resubmit.get_json()

        # Must have same Order ID (NO duplicate order created)
        self.assertEqual(resubmitted_order['id'], order_id)
        # Must return to Pending
        self.assertEqual(resubmitted_order['status'], 'Pending')
        self.assertEqual(float(resubmitted_order['price']), 8.40)
        self.assertEqual(float(resubmitted_order['total']), 168.00)
        # Decision history must be preserved
        history_statuses = [h.get('status') for h in resubmitted_order.get('status_history', [])]
        self.assertIn('Rejected', history_statuses)
        self.assertEqual(history_statuses[-1], 'Pending')

        # Notification must be marked resolved/read
        res_notif_after = self.client.get('/api/notifications', headers=self.sales_headers)
        updated_notif = next((n for n in res_notif_after.get_json() if n.get('order_id') == order_id), None)
        if updated_notif:
            self.assertTrue(updated_notif['is_read'])

        # Step 5: Admin reviews again and approves the corrected order
        res_second_approve = self.client.patch(f'/api/orders/{order_id}/review', headers=self.admin_headers, json={
            'decision': 'approve'
        })
        self.assertEqual(res_second_approve.status_code, 200)
        final_order = res_second_approve.get_json()
        self.assertEqual(final_order['status'], 'Approved')


if __name__ == '__main__':
    unittest.main()

