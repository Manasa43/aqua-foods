"""
Unit and Integration Tests for AquaFoods Order Management:
- Task 1: Fix Reject Order (admin rejection, status update, notification, prevent double rejection)
- Task 2: Add Delete Order (permanent deletion for unapproved, soft-delete cancellation with inventory restoration for approved, payment/shipment protection, RBAC)
"""

import json
import os
import sys
import unittest
from decimal import Decimal

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data
from app.database.users import ensure_auth_schema, create_user
from app.services.auth import hash_password


class OrderDeleteRejectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        conn = get_connection()
        cls.cleanup_order_ids = []
        cls.cleanup_shipment_ids = []

        try:
            ensure_auth_schema(conn)
            test_users = [
                ("Del Admin", "del_admin@abcseafoods.com", "AdminPass@123", "ADMIN"),
                ("Del Sales1", "del_sales1@abcseafoods.com", "SalesPass@123", "SALES_PERSON"),
                ("Del Sales2", "del_sales2@abcseafoods.com", "SalesPass@123", "SALES_PERSON"),
                ("Del Warehouse", "del_wh@abcseafoods.com", "WarehousePass@123", "WAREHOUSE_PERSON"),
            ]
            with conn.cursor() as cur:
                emails = [u[1] for u in test_users]
                cur.execute("DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));", (emails,))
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
                cls.user_ids[email] = u['id']
        finally:
            conn.close()

        refresh_runtime_data()

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                emails = [
                    "del_admin@abcseafoods.com",
                    "del_sales1@abcseafoods.com",
                    "del_sales2@abcseafoods.com",
                    "del_wh@abcseafoods.com",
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

        res_admin = self.client.post('/api/auth/login', json={'email': 'del_admin@abcseafoods.com', 'password': 'AdminPass@123'})
        self.admin_headers = {'Authorization': f'Bearer {res_admin.get_json()["token"]}'}

        res_sales1 = self.client.post('/api/auth/login', json={'email': 'del_sales1@abcseafoods.com', 'password': 'SalesPass@123'})
        self.sales1_headers = {'Authorization': f'Bearer {res_sales1.get_json()["token"]}'}

        res_sales2 = self.client.post('/api/auth/login', json={'email': 'del_sales2@abcseafoods.com', 'password': 'SalesPass@123'})
        self.sales2_headers = {'Authorization': f'Bearer {res_sales2.get_json()["token"]}'}

        res_wh = self.client.post('/api/auth/login', json={'email': 'del_wh@abcseafoods.com', 'password': 'WarehousePass@123'})
        self.wh_headers = {'Authorization': f'Bearer {res_wh.get_json()["token"]}'}

    # ========================================================
    # TASK 1: FIX REJECT ORDER TESTS
    # ========================================================

    def test_01_admin_reject_pending_order_success(self):
        """Test rejection updates status to Rejected, records reason & by, and creates notification."""
        # 1. Sales creates order
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 10,
            'price': 9.00,
            'specification': 'Spec for reject test'
        })
        self.assertEqual(res.status_code, 201)
        order = res.get_json()
        order_id = order['id']
        self.cleanup_order_ids.append(order_id)
        self.assertEqual(order['status'], 'Pending')

        # 2. Admin rejects via /api/orders/<id>/reject
        res_reject = self.client.post(f'/api/orders/{order_id}/reject', headers=self.admin_headers, json={
            'reason': 'Customer credit limit reached'
        })
        self.assertEqual(res_reject.status_code, 200)
        rejected_order = res_reject.get_json()
        self.assertEqual(rejected_order['status'], 'Rejected')
        self.assertEqual(rejected_order['rejection_reason'], 'Customer credit limit reached')
        self.assertEqual(rejected_order['rejected_by'], self.user_ids['del_admin@abcseafoods.com'])
        self.assertIsNotNone(rejected_order.get('rejected_at'))

        # Verify audit history
        history = rejected_order.get('status_history') or []
        self.assertTrue(any(h.get('status') == 'Rejected' and 'credit limit' in h.get('reason', '') for h in history))

        # Verify notification created for salesperson
        conn = get_connection()
        try:
            notif = conn.execute(
                "SELECT * FROM notifications WHERE order_id = %s AND user_id = %s",
                (order_id, self.user_ids['del_sales1@abcseafoods.com'])
            ).fetchone()
            if notif is None:
                self.fail("Expected ORDER_REJECTED notification for salesperson")
            self.assertEqual(notif['type'], 'ORDER_REJECTED')
            self.assertIn('credit limit', notif['message'])
        finally:
            conn.close()

        # 3. Trying to reject again must fail with 400
        res_double_reject = self.client.post(f'/api/orders/{order_id}/reject', headers=self.admin_headers, json={
            'reason': 'Reject again'
        })
        self.assertEqual(res_double_reject.status_code, 400)
        self.assertIn("cannot be rejected", res_double_reject.get_json()['error'])

    def test_02_admin_review_endpoint_reject(self):
        """Test rejection via PATCH /api/orders/<id>/review with decision='reject'."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 5,
            'price': 10.00,
            'specification': 'Spec for review reject test'
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        res_review = self.client.patch(f'/api/orders/{order_id}/review', headers=self.admin_headers, json={
            'decision': 'reject',
            'reason': 'Price mismatch on item'
        })
        self.assertEqual(res_review.status_code, 200)
        rejected = res_review.get_json()
        self.assertEqual(rejected['status'], 'Rejected')
        self.assertEqual(rejected['rejection_reason'], 'Price mismatch on item')

    def test_03_reject_approved_order_blocked(self):
        """Test that already approved orders cannot be rejected."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 5,
            'price': 8.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        # Approve
        res_app = self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)
        self.assertEqual(res_app.status_code, 200)

        # Attempt reject
        res_rej = self.client.post(f'/api/orders/{order_id}/reject', headers=self.admin_headers, json={
            'reason': 'Try to reject approved'
        })
        self.assertEqual(res_rej.status_code, 400)
        self.assertIn("Only Pending orders can be rejected", res_rej.get_json()['error'])

    # ========================================================
    # TASK 2: DELETE ORDER TESTS (PERMANENT & SOFT-DELETE)
    # ========================================================

    def test_04_admin_delete_pending_order_permanent(self):
        """Test permanent deletion of unapproved pending order."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 8,
            'price': 7.50,
        })
        order_id = res.get_json()['id']

        # Delete via DELETE /api/orders/<id>
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.admin_headers)
        self.assertEqual(res_del.status_code, 200)
        body = res_del.get_json()
        self.assertTrue(body.get('deleted'))
        self.assertEqual(body.get('action'), 'deleted')

        # Verify completely deleted from DB
        conn = get_connection()
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,)).fetchone()
            self.assertIsNone(row)
        finally:
            conn.close()

    def test_05_admin_delete_rejected_order_permanent(self):
        """Test permanent deletion of rejected order cleans up notifications."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 8,
            'price': 7.50,
        })
        order_id = res.get_json()['id']

        # Reject it
        self.client.post(f'/api/orders/{order_id}/reject', headers=self.admin_headers, json={
            'reason': 'Rejected for delete test'
        })

        # Delete it via POST /api/orders/<id>/delete
        res_del = self.client.post(f'/api/orders/{order_id}/delete', headers=self.admin_headers, json={
            'reason': 'Customer requested cancellation'
        })
        self.assertEqual(res_del.status_code, 200)
        self.assertTrue(res_del.get_json().get('deleted'))

        conn = get_connection()
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,)).fetchone()
            self.assertIsNone(row)
            notifs = conn.execute("SELECT * FROM notifications WHERE order_id = %s", (order_id,)).fetchall()
            self.assertEqual(len(notifs), 0)
        finally:
            conn.close()

    def test_06_salesperson_can_delete_own_pending_order(self):
        """Test salesperson can delete their own pending order."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 6,
            'price': 11.00,
        })
        order_id = res.get_json()['id']

        # Sales1 deletes own order
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.sales1_headers)
        self.assertEqual(res_del.status_code, 200)
        self.assertTrue(res_del.get_json().get('deleted'))

    def test_07_salesperson_cannot_delete_other_sales_order(self):
        """Test salesperson cannot delete an order created by another salesperson."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 6,
            'price': 11.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        # Sales2 tries to delete Sales1's order
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.sales2_headers)
        self.assertEqual(res_del.status_code, 403)
        self.assertIn("only delete orders they created", res_del.get_json()['error'])

    def test_08_salesperson_cannot_delete_approved_order(self):
        """Test salesperson cannot delete an approved order."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 6,
            'price': 11.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        # Admin approves
        self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)

        # Sales1 tries to delete approved order
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.sales1_headers)
        self.assertEqual(res_del.status_code, 403)
        self.assertIn("unapproved orders", res_del.get_json()['error'])

    def test_09_warehouse_cannot_delete_orders(self):
        """Test warehouse user is forbidden from deleting orders."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 6,
            'price': 11.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.wh_headers)
        self.assertEqual(res_del.status_code, 403)

    def test_10_approved_order_soft_delete_with_inventory_restore(self):
        """
        Data Safety Test:
        Approved order with invoice & stock movements must NOT be destructively deleted.
        It must execute cancellation workflow:
        - Order status becomes 'Cancelled'
        - Deducted stock is restored
        - Invoice marked VOIDED
        - Pending QBO outbox marked CANCELLED
        - Audit trail appended to status_history
        """
        conn = get_connection()
        try:
            inv_before = conn.execute(
                "SELECT quantity, reserved FROM inventory WHERE warehouse_id = 'WH-001' AND product_id = 'PRD-001'"
            ).fetchone()
            if inv_before is None:
                self.fail("Expected WH-001/PRD-001 inventory row")
            qty_initial = Decimal(str(inv_before['quantity']))
            reserved_initial = Decimal(str(inv_before['reserved']))
        finally:
            conn.close()

        qty_ordered = Decimal('12.00')

        # 1. Create and approve order
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': float(qty_ordered),
            'price': 15.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        res_app = self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)
        self.assertEqual(res_app.status_code, 200)

        # Verify stock was reserved (and On Hand left unchanged) upon approval
        conn = get_connection()
        try:
            inv_after_app = conn.execute(
                "SELECT quantity, reserved FROM inventory WHERE warehouse_id = 'WH-001' AND product_id = 'PRD-001'"
            ).fetchone()
            if inv_after_app is None:
                self.fail("Expected WH-001/PRD-001 inventory row after approval")
            self.assertEqual(Decimal(str(inv_after_app['quantity'])), qty_initial)
            self.assertEqual(Decimal(str(inv_after_app['reserved'])), reserved_initial + qty_ordered)
        finally:
            conn.close()

        # 2. Admin deletes / cancels the approved order
        res_cancel = self.client.delete(
            f'/api/orders/{order_id}',
            headers=self.admin_headers,
            json={'reason': 'Customer requested cancellation prior to packing'}
        )
        self.assertEqual(res_cancel.status_code, 200)
        cancelled = res_cancel.get_json()
        self.assertEqual(cancelled.get('action'), 'cancelled')
        self.assertFalse(cancelled.get('deleted'))
        self.assertEqual(cancelled.get('status'), 'Cancelled')

        # 3. Verify reservation was RELEASED back to original reserved while On Hand stayed intact
        conn = get_connection()
        try:
            inv_after_cancel = conn.execute(
                "SELECT quantity, reserved FROM inventory WHERE warehouse_id = 'WH-001' AND product_id = 'PRD-001'"
            ).fetchone()
            if inv_after_cancel is None:
                self.fail("Expected WH-001/PRD-001 inventory row after cancellation")
            self.assertEqual(Decimal(str(inv_after_cancel['quantity'])), qty_initial)
            self.assertEqual(Decimal(str(inv_after_cancel['reserved'])), reserved_initial)

            # Verify compensating reservation release movement
            restore_mov = conn.execute(
                "SELECT * FROM inventory_movements WHERE order_id = %s AND movement_type = 'ORDER_CANCELLATION_RELEASE'",
                (order_id,)
            ).fetchone()
            if restore_mov is None:
                self.fail("Expected ORDER_CANCELLATION_RELEASE inventory movement")
            self.assertEqual(Decimal(str(restore_mov['quantity_delta'])), -qty_ordered)

            # Verify invoice is VOIDED
            invoice = conn.execute("SELECT * FROM invoices WHERE order_id = %s", (order_id,)).fetchone()
            if invoice is None:
                self.fail("Expected invoice for cancelled order")
            self.assertEqual(invoice['status'], 'VOIDED')

            # Verify QBO outbox is CANCELLED
            outbox = conn.execute(
                "SELECT * FROM quickbooks_outbox WHERE entity_type = 'INVOICE' AND entity_id = %s",
                (invoice['id'],)
            ).fetchone()
            if outbox:
                self.assertEqual(outbox['status'], 'CANCELLED')

            # Verify order row still exists in DB with status Cancelled
            order_row = conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,)).fetchone()
            if order_row is None:
                self.fail("Expected cancelled order row in database")
            self.assertEqual(order_row['status'], 'Cancelled')
            history = json.loads(order_row['status_history'])
            self.assertTrue(any(h.get('status') == 'Cancelled' and 'prior to packing' in h.get('reason', '') for h in history))
        finally:
            conn.close()

    def test_11_cannot_delete_order_with_paid_invoice(self):
        """Orders with recorded payments must be protected against deletion/cancellation."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 5,
            'price': 10.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)

        # Simulate a payment recorded on the invoice
        conn = get_connection()
        try:
            conn.execute("UPDATE invoices SET paid_amount = 25.00, status = 'PARTIALLY_PAID' WHERE order_id = %s", (order_id,))
            conn.commit()
        finally:
            conn.close()

        # Admin tries to delete/cancel order
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.admin_headers)
        self.assertEqual(res_del.status_code, 400)
        self.assertIn("payments have already been collected", res_del.get_json()['error'])

    def test_12_cannot_delete_order_with_in_transit_shipment(self):
        """Orders with active/delivered shipments must be protected against deletion/cancellation."""
        res = self.client.post('/api/orders', headers=self.sales1_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 5,
            'price': 10.00,
        })
        order_id = res.get_json()['id']
        self.cleanup_order_ids.append(order_id)

        self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)

        # Insert active shipment
        conn = get_connection()
        shp_id = f"SHP-TEST-{order_id[-6:]}"
        try:
            conn.execute(
                """
                INSERT INTO shipments (id, order_id, customer, status, carrier, tracking_number)
                VALUES (%s, %s, 'Customer test', 'In-transit', 'FedEx', 'TRACK12345')
                """,
                (shp_id, order_id)
            )
            conn.commit()
            self.cleanup_shipment_ids.append(shp_id)
        finally:
            conn.close()

        # Admin tries to delete/cancel order
        res_del = self.client.delete(f'/api/orders/{order_id}', headers=self.admin_headers)
        self.assertEqual(res_del.status_code, 400)
        self.assertIn("linked shipment", res_del.get_json()['error'])


if __name__ == '__main__':
    unittest.main()
