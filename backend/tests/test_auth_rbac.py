"""
Comprehensive test suite for Authentication and Role-Based Access Control (RBAC).
Tests Scenarios A through G as specified in requirements.
"""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

# Ensure backend root is on sys.path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data, orders, shipments
from app.database.users import ensure_auth_schema, create_user, get_user_by_email
from app.services.auth import hash_password, generate_token


class AuthRBACTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        conn = get_connection()
        try:
            ensure_auth_schema(conn)

            test_emails = [
                "admin_test@abcseafoods.com",
                "sales_test@abcseafoods.com",
                "warehouse_test@abcseafoods.com",
                "admin_test@riyaseafoods.com",
                "sales_test@riyaseafoods.com",
                "warehouse_test@riyaseafoods.com",
                "ravi@company.com",
                "suresh@company.com",
                "rogue@company.com",
                "unauth@company.com",
            ]
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));",
                    (test_emails,)
                )
                cur.execute(
                    "DELETE FROM users WHERE email = ANY(%s);",
                    (test_emails,)
                )
                conn.commit()

            # Seed test users
            create_user(
                conn,
                name="Test Admin",
                email="admin_test@abcseafoods.com",
                password_hash=hash_password("AdminPass@123"),
                role="ADMIN",
                is_active=True,
            )
            create_user(
                conn,
                name="Test Sales",
                email="sales_test@abcseafoods.com",
                password_hash=hash_password("SalesPass@123"),
                role="SALES_PERSON",
                is_active=True,
            )
            create_user(
                conn,
                name="Test Warehouse",
                email="warehouse_test@abcseafoods.com",
                password_hash=hash_password("WarehousePass@123"),
                role="WAREHOUSE_PERSON",
                is_active=True,
            )
        finally:
            conn.close()

        refresh_runtime_data()

    test_order_ids = []
    test_shipment_ids = []

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                test_emails = [
                    "admin_test@abcseafoods.com",
                    "sales_test@abcseafoods.com",
                    "warehouse_test@abcseafoods.com",
                    "admin_test@riyaseafoods.com",
                    "sales_test@riyaseafoods.com",
                    "warehouse_test@riyaseafoods.com",
                    "ravi@company.com",
                    "suresh@company.com",
                    "rogue@company.com",
                    "unauth@company.com",
                ]
                cur.execute(
                    "DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s));",
                    (test_emails,)
                )
                cur.execute(
                    "DELETE FROM users WHERE email = ANY(%s);",
                    (test_emails,)
                )
                if cls.test_shipment_ids:
                    cur.execute(
                        "DELETE FROM shipments WHERE id = ANY(%s);",
                        (cls.test_shipment_ids,)
                    )
                if cls.test_order_ids:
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
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        """
                        DELETE FROM quickbooks_outbox
                        WHERE entity_type = 'INVOICE'
                          AND entity_id IN (SELECT id FROM invoices WHERE order_id = ANY(%s));
                        """,
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "UPDATE orders SET invoice_id = NULL WHERE id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "DELETE FROM invoices WHERE order_id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "DELETE FROM inventory_movements WHERE order_id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "DELETE FROM notifications WHERE order_id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "DELETE FROM shipments WHERE order_id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                    cur.execute(
                        "DELETE FROM orders WHERE id = ANY(%s);",
                        (cls.test_order_ids,),
                    )
                conn.commit()
        finally:
            conn.close()
        refresh_runtime_data()

    def setUp(self):
        self.client = app.test_client()

        # Login each role to get tokens
        admin_login = self.client.post('/api/auth/login', json={
            'email': 'admin_test@abcseafoods.com',
            'password': 'AdminPass@123'
        })
        self.admin_token = admin_login.get_json()['token']
        self.admin_headers = {'Authorization': f'Bearer {self.admin_token}'}

        sales_login = self.client.post('/api/auth/login', json={
            'email': 'sales_test@abcseafoods.com',
            'password': 'SalesPass@123'
        })
        self.sales_token = sales_login.get_json()['token']
        self.sales_headers = {'Authorization': f'Bearer {self.sales_token}'}

        warehouse_login = self.client.post('/api/auth/login', json={
            'email': 'warehouse_test@abcseafoods.com',
            'password': 'WarehousePass@123'
        })
        self.warehouse_token = warehouse_login.get_json()['token']
        self.warehouse_headers = {'Authorization': f'Bearer {self.warehouse_token}'}

    # ========================================================
    # A. UNAUTHENTICATED
    # ========================================================

    def test_unauthenticated_protected_api_returns_401(self):
        """Unauthenticated requests to protected APIs must return 401 Unauthorized."""
        res_orders = self.client.get('/api/orders')
        self.assertEqual(res_orders.status_code, 401)
        self.assertIn("error", res_orders.get_json())

        res_master = self.client.get('/api/master-data')
        self.assertEqual(res_master.status_code, 401)

        res_shipments = self.client.get('/api/shipments')
        self.assertEqual(res_shipments.status_code, 401)

    # ========================================================
    # B. ADMIN ROLE
    # ========================================================

    def test_admin_login_and_order_approval(self):
        """Admin can log in, view orders, and approve/reject orders."""
        res_orders = self.client.get('/api/orders', headers=self.admin_headers)
        self.assertEqual(res_orders.status_code, 200)
        orders_list = res_orders.get_json()
        self.assertIsInstance(orders_list, list)

        # Create a fresh Pending order to approve
        res_create_approve = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 1,
            'price': 8.4,
        })
        self.assertEqual(res_create_approve.status_code, 201)
        approve_order_id = res_create_approve.get_json()['id']
        AuthRBACTests.test_order_ids.append(approve_order_id)

        # Admin approves order via dedicated POST /api/orders/<id>/approve
        res_approve = self.client.post(f'/api/orders/{approve_order_id}/approve', headers=self.admin_headers)
        self.assertEqual(res_approve.status_code, 200)
        self.assertEqual(res_approve.get_json()['status'], 'Approved')

        # Already-approved order cannot be rejected via review endpoint
        res_reject_approved = self.client.patch(f'/api/orders/{approve_order_id}/review', headers=self.admin_headers, json={
            'decision': 'reject'
        })
        self.assertEqual(res_reject_approved.status_code, 400)

        # Create a second fresh Pending order to reject
        res_create_reject = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 1,
            'price': 8.4,
        })
        self.assertEqual(res_create_reject.status_code, 201)
        reject_order_id = res_create_reject.get_json()['id']
        AuthRBACTests.test_order_ids.append(reject_order_id)

        # Admin rejects Pending order via review endpoint
        res_reject = self.client.patch(f'/api/orders/{reject_order_id}/review', headers=self.admin_headers, json={
            'decision': 'reject'
        })
        self.assertEqual(res_reject.status_code, 200)
        self.assertEqual(res_reject.get_json()['status'], 'Rejected')

    # ========================================================
    # C. SALES_PERSON ROLE & SECURITY
    # ========================================================

    def test_salesperson_can_create_order_but_cannot_approve(self):
        """Salesperson can create order, but backend MUST reject approval with 403 Forbidden."""
        # 1. Create order
        res_create = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 1,
            'price': 8.4,
        })
        self.assertEqual(res_create.status_code, 201)
        created_order = res_create.get_json()
        order_id = created_order['id']
        AuthRBACTests.test_order_ids.append(order_id)
        self.assertEqual(created_order['status'], 'Pending')

        # 2. Salesperson attempts to call POST /api/orders/<id>/approve -> MUST BE 403 Forbidden
        res_approve = self.client.post(f'/api/orders/{order_id}/approve', headers=self.sales_headers)
        self.assertEqual(res_approve.status_code, 403)
        self.assertIn("Forbidden", res_approve.get_json()['error'])

        # 3. Salesperson attempts to call PATCH /api/orders/<id>/review -> MUST BE 403 Forbidden
        res_review = self.client.patch(f'/api/orders/{order_id}/review', headers=self.sales_headers, json={
            'decision': 'approve'
        })
        self.assertEqual(res_review.status_code, 403)

        # 4. Salesperson attempts to call Admin-only price update -> MUST BE 403 Forbidden
        res_price = self.client.put('/api/products/PRD-001/price', headers=self.sales_headers, json={
            'price': 20.0
        })
        self.assertEqual(res_price.status_code, 403)

    # ========================================================
    # D. WAREHOUSE_PERSON ROLE & FULFILLMENT
    # ========================================================

    def test_warehouse_cannot_approve_but_can_manage_shipment(self):
        """Warehouse cannot approve orders (403), but can stage and update shipments."""
        # 1. Create a fresh Pending order using Salesperson
        res_new = self.client.post('/api/orders', headers=self.sales_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 1,
            'price': 8.4,
        })
        self.assertEqual(res_new.status_code, 201)
        target_order = res_new.get_json()
        AuthRBACTests.test_order_ids.append(target_order['id'])

        # 2. Warehouse attempts to approve -> 403 Forbidden
        res_approve = self.client.post(f'/api/orders/{target_order["id"]}/approve', headers=self.warehouse_headers)
        self.assertEqual(res_approve.status_code, 403)

        # 3. Admin approves the Pending order -> 200 OK
        res_admin_approve = self.client.post(f'/api/orders/{target_order["id"]}/approve', headers=self.admin_headers)
        self.assertEqual(res_admin_approve.status_code, 200)

        # 3. Warehouse attempts to create order -> 403 Forbidden
        res_create = self.client.post('/api/orders', headers=self.warehouse_headers, json={
            'customer_id': 'CUS-001',
            'product_id': 'PRD-001',
            'warehouse_id': 'WH-001',
            'quantity': 1,
            'price': 8.4,
        })
        self.assertEqual(res_create.status_code, 403)

        # 4. Warehouse creates a shipment for approved order -> 201 Created (starts at Ordered)
        res_shipment = self.client.post('/api/shipments', headers=self.warehouse_headers, json={
            'order_id': target_order['id'],
            'carrier': 'ColdChain Logistics',
            'tracking_number': 'CCL-998877',
        })
        self.assertEqual(res_shipment.status_code, 201)
        shipment = res_shipment.get_json()
        shipment_id = shipment['id']
        AuthRBACTests.test_shipment_ids.append(shipment_id)
        self.assertEqual(shipment['status'], 'Ordered')

        # 5. Warehouse advances shipment Ordered -> Packed -> In Transit -> 200 OK
        res_pack = self.client.patch(f'/api/shipments/{shipment_id}', headers=self.warehouse_headers, json={
            'status': 'Packed',
            'event_title': 'Packed at cold store'
        })
        self.assertEqual(res_pack.status_code, 200)
        self.assertEqual(res_pack.get_json()['status'], 'Packed')

        res_update = self.client.patch(f'/api/shipments/{shipment_id}', headers=self.warehouse_headers, json={
            'status': 'In Transit',
            'event_title': 'Dispatched from cold store'
        })
        self.assertEqual(res_update.status_code, 200)
        self.assertEqual(res_update.get_json()['status'], 'In Transit')

    # ========================================================
    # E. INVALID LOGIN
    # ========================================================

    def test_invalid_login_handling(self):
        """Invalid credentials and empty inputs must return proper error responses."""
        # Empty fields
        res_empty = self.client.post('/api/auth/login', json={})
        self.assertEqual(res_empty.status_code, 400)

        # Wrong password
        res_wrong_pw = self.client.post('/api/auth/login', json={
            'email': 'admin_test@abcseafoods.com',
            'password': 'WrongPassword123'
        })
        self.assertEqual(res_wrong_pw.status_code, 401)
        self.assertIn("Invalid email or password", res_wrong_pw.get_json()['error'])

        # Nonexistent email
        res_no_user = self.client.post('/api/auth/login', json={
            'email': 'nobody@abcseafoods.com',
            'password': 'SomePassword123'
        })
        self.assertEqual(res_no_user.status_code, 401)

    # ========================================================
    # F. FORGOT PASSWORD & RESET PASSWORD
    # ========================================================

    def test_forgot_password_and_reset_workflow(self):
        """Test complete token generation, password reset, and single-use token invalidation."""
        # 1. Request reset
        res_forgot = self.client.post('/api/auth/forgot-password', json={
            'email': 'sales_test@abcseafoods.com'
        })
        self.assertEqual(res_forgot.status_code, 200)
        data = res_forgot.get_json()
        self.assertIn("message", data)
        token = data.get('dev_token')
        self.assertIsNotNone(token, "Dev token should be returned in non-production")

        # 2. Reset password using token
        res_reset = self.client.post('/api/auth/reset-password', json={
            'token': token,
            'password': 'NewSalesPassword@2026'
        })
        self.assertEqual(res_reset.status_code, 200)

        # 3. Old password should fail
        res_old_login = self.client.post('/api/auth/login', json={
            'email': 'sales_test@abcseafoods.com',
            'password': 'SalesPass@123'
        })
        self.assertEqual(res_old_login.status_code, 401)

        # 4. New password succeeds
        res_new_login = self.client.post('/api/auth/login', json={
            'email': 'sales_test@abcseafoods.com',
            'password': 'NewSalesPassword@2026'
        })
        self.assertEqual(res_new_login.status_code, 200)

        # 5. Token is single-use: reuse must fail
        res_reuse = self.client.post('/api/auth/reset-password', json={
            'token': token,
            'password': 'AnotherPassword@999'
        })
        self.assertEqual(res_reuse.status_code, 400)
        self.assertIn("already been used", res_reuse.get_json()['error'])

        # Reset password back to standard for subsequent tests
        conn = get_connection()
        try:
            from app.database.users import update_user_password
            user = get_user_by_email(conn, 'sales_test@abcseafoods.com')
            # pyrefly: ignore [unsupported-operation]
            update_user_password(conn, user['id'], hash_password('SalesPass@123'))
        finally:
            conn.close()

    # ========================================================
    # G. SECURITY & PASSWORD PRIVACY
    # ========================================================

    def test_passwords_never_exposed(self):
        """Password hashes must never be exposed via login, me, or user list endpoints."""
        res_login = self.client.post('/api/auth/login', json={
            'email': 'admin_test@abcseafoods.com',
            'password': 'AdminPass@123'
        })
        data = res_login.get_json()
        self.assertNotIn("password", data['user'])
        self.assertNotIn("password_hash", data['user'])

        res_me = self.client.get('/api/auth/me', headers=self.admin_headers)
        me_user = res_me.get_json()['user']
        self.assertNotIn("password", me_user)
        self.assertNotIn("password_hash", me_user)

    # ========================================================
    # H. ADMIN USER MANAGEMENT & USER LIFECYCLE
    # ========================================================

    def test_admin_user_management_lifecycle(self):
        """Admin can list users, create SALES_PERSON (Ravi) and WAREHOUSE_PERSON (Suresh),

        update roles, toggle active status, and reset passwords.
        """
        # Ensure fresh state for Ravi and Suresh
        conn = get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM users WHERE email IN ('ravi@company.com', 'suresh@company.com', 'rogue@company.com')"
                )
            conn.commit()
        finally:
            conn.close()

        # 1. Admin lists users
        res_list = self.client.get('/api/auth/users', headers=self.admin_headers)
        self.assertEqual(res_list.status_code, 200)
        self.assertIn('users', res_list.get_json())

        # Non-admin cannot list users -> 403 Forbidden
        res_sales_list = self.client.get('/api/auth/users', headers=self.sales_headers)
        self.assertEqual(res_sales_list.status_code, 403)

        # 2. Admin creates SALES_PERSON: Ravi
        res_ravi = self.client.post('/api/auth/users', headers=self.admin_headers, json={
            'name': 'Ravi',
            'email': 'ravi@company.com',
            'role': 'SALES_PERSON',
            'password': 'RaviSecure@123'
        })
        self.assertEqual(res_ravi.status_code, 201)
        ravi_data = res_ravi.get_json()['user']
        self.assertEqual(ravi_data['name'], 'Ravi')
        self.assertEqual(ravi_data['role'], 'SALES_PERSON')
        self.assertNotIn('password_hash', ravi_data)

        # Ravi logs in
        res_ravi_login = self.client.post('/api/auth/login', json={
            'email': 'ravi@company.com',
            'password': 'RaviSecure@123'
        })
        self.assertEqual(res_ravi_login.status_code, 200)
        self.assertEqual(res_ravi_login.get_json()['user']['role'], 'SALES_PERSON')

        # 3. Admin creates WAREHOUSE_PERSON: Suresh
        res_suresh = self.client.post('/api/auth/users', headers=self.admin_headers, json={
            'name': 'Suresh',
            'email': 'suresh@company.com',
            'role': 'WAREHOUSE_PERSON',
            'password': 'SureshSecure@123'
        })
        self.assertEqual(res_suresh.status_code, 201)
        suresh_id = res_suresh.get_json()['user']['id']

        # Suresh logs in
        res_suresh_login = self.client.post('/api/auth/login', json={
            'email': 'suresh@company.com',
            'password': 'SureshSecure@123'
        })
        self.assertEqual(res_suresh_login.status_code, 200)
        self.assertEqual(res_suresh_login.get_json()['user']['role'], 'WAREHOUSE_PERSON')

        # 4. Deactivate Suresh -> Login must be rejected
        res_deact = self.client.patch(f'/api/auth/users/{suresh_id}', headers=self.admin_headers, json={
            'is_active': False
        })
        self.assertEqual(res_deact.status_code, 200)
        self.assertFalse(res_deact.get_json()['user']['is_active'])

        res_deact_login = self.client.post('/api/auth/login', json={
            'email': 'suresh@company.com',
            'password': 'SureshSecure@123'
        })
        self.assertEqual(res_deact_login.status_code, 403)
        self.assertIn("deactivated", res_deact_login.get_json()['error'])

        # Reactivate Suresh
        self.client.patch(f'/api/auth/users/{suresh_id}', headers=self.admin_headers, json={
            'is_active': True
        })

        # 5. Admin resets Suresh's password
        res_reset_pw = self.client.post(f'/api/auth/users/{suresh_id}/reset-password', headers=self.admin_headers, json={
            'password': 'SureshNewPassword@2026'
        })
        self.assertEqual(res_reset_pw.status_code, 200)

        # Suresh logs in with new password
        res_suresh_new_login = self.client.post('/api/auth/login', json={
            'email': 'suresh@company.com',
            'password': 'SureshNewPassword@2026'
        })
        self.assertEqual(res_suresh_new_login.status_code, 200)

        # 6. Invalid role rejected -> 400 Bad Request
        res_invalid_create = self.client.post('/api/auth/users', headers=self.admin_headers, json={
            'name': 'Invalid Role User',
            'email': 'rogue@company.com',
            'role': 'SUPER_UNKNOWN',
            'password': 'RoguePassword@123'
        })
        self.assertEqual(res_invalid_create.status_code, 400)

        # 7. Non-admin cannot create users -> 403 Forbidden
        res_sales_create = self.client.post('/api/auth/users', headers=self.sales_headers, json={
            'name': 'Unauthorized User',
            'email': 'unauth@company.com',
            'role': 'SALES_PERSON',
            'password': 'Password@123'
        })
        self.assertEqual(res_sales_create.status_code, 403)

    # ========================================================
    # I. MULTIPLE ADMIN ACCOUNT MANAGEMENT & GUARDS
    # ========================================================

    def test_multiple_admin_account_management_lifecycle(self):
        """
        Authorized Admin can create multiple Admins, view Admin list, activate/deactivate
        Admin accounts, enforce last-active-admin & self-lockout protections, block
        Sales/Warehouse access, and never expose password hashes.
        """
        test_emails = (
            'admin2@company.com',
            'admin3@company.com',
            'unauth.admin@company.com',
            'unauth.admin2@company.com',
        )
        conn = get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM users WHERE email = ANY(%s)",
                    (list(test_emails),),
                )
            conn.commit()
        finally:
            conn.close()

        me_res = self.client.get('/api/auth/me', headers=self.admin_headers)
        self.assertEqual(me_res.status_code, 200)
        admin_self_id = me_res.get_json()['user']['id']

        # 1. Sales & Warehouse cannot access Admin management APIs -> 403 Forbidden
        for role_headers in (self.sales_headers, self.warehouse_headers):
            self.assertEqual(self.client.get('/api/auth/admins', headers=role_headers).status_code, 403)
            self.assertEqual(
                self.client.post('/api/auth/admins', headers=role_headers, json={
                    'name': 'Unauth Admin',
                    'email': 'unauth.admin@company.com',
                    'password': 'Password@123',
                }).status_code,
                403,
            )
            self.assertEqual(
                self.client.post('/api/auth/users', headers=role_headers, json={
                    'name': 'Unauth Admin 2',
                    'email': 'unauth.admin2@company.com',
                    'role': 'ADMIN',
                    'password': 'Password@123',
                }).status_code,
                403,
            )
            self.assertEqual(
                self.client.patch(f"/api/auth/admins/{admin_self_id}", headers=role_headers, json={
                    'is_active': False,
                }).status_code,
                403,
            )

        # Unauthenticated calls must return 401
        self.assertEqual(self.client.get('/api/auth/admins').status_code, 401)
        self.assertEqual(self.client.post('/api/auth/admins', json={}).status_code, 401)

        # 2. Existing Admin creates Admin #2 via /api/auth/users and Admin #3 via /api/auth/admins
        res_admin2 = self.client.post('/api/auth/users', headers=self.admin_headers, json={
            'name': 'Second Admin',
            'email': 'admin2@company.com',
            'role': 'ADMIN',
            'password': 'AdminTwoPass@123',
        })
        self.assertEqual(res_admin2.status_code, 201)
        admin2_user = res_admin2.get_json()['user']
        self.assertEqual(admin2_user['role'], 'ADMIN')
        self.assertTrue(admin2_user['is_active'])
        self.assertNotIn('password', admin2_user)
        self.assertNotIn('password_hash', admin2_user)

        res_admin3 = self.client.post('/api/auth/admins', headers=self.admin_headers, json={
            'name': 'Third Admin',
            'email': 'admin3@company.com',
            'password': 'AdminThreePass@123',
        })
        self.assertEqual(res_admin3.status_code, 201)
        admin3_user = res_admin3.get_json()['user']
        self.assertEqual(admin3_user['role'], 'ADMIN')
        self.assertNotIn('password', admin3_user)
        self.assertNotIn('password_hash', admin3_user)

        # Duplicate admin email must be rejected
        res_dup = self.client.post('/api/auth/admins', headers=self.admin_headers, json={
            'name': 'Dup Admin',
            'email': 'admin2@company.com',
            'password': 'AnotherPass@123',
        })
        self.assertEqual(res_dup.status_code, 400)

        # 3. View list of Admins without password hashes
        res_admins_list = self.client.get('/api/auth/admins', headers=self.admin_headers)
        self.assertEqual(res_admins_list.status_code, 200)
        admins_payload = res_admins_list.get_json()
        admins_list = admins_payload['admins']
        emails = {u['email'] for u in admins_list}
        self.assertIn('admin2@company.com', emails)
        self.assertIn('admin3@company.com', emails)
        for u in admins_list:
            self.assertEqual(u['role'], 'ADMIN')
            self.assertNotIn('password', u)
            self.assertNotIn('password_hash', u)

        # Filtered /api/auth/users?role=ADMIN also lists Admins safely
        res_filtered = self.client.get('/api/auth/users?role=ADMIN', headers=self.admin_headers)
        self.assertEqual(res_filtered.status_code, 200)
        for u in res_filtered.get_json()['users']:
            self.assertEqual(u['role'], 'ADMIN')
            self.assertNotIn('password_hash', u)

        # 4. Each new Admin can independently log in and access Admin APIs
        res_login2 = self.client.post('/api/auth/login', json={
            'email': 'admin2@company.com',
            'password': 'AdminTwoPass@123',
        })
        self.assertEqual(res_login2.status_code, 200)
        login2_data = res_login2.get_json()
        self.assertEqual(login2_data['user']['role'], 'ADMIN')
        self.assertNotIn('password_hash', login2_data['user'])
        admin2_headers = {'Authorization': f"Bearer {login2_data['token']}"}

        self.assertEqual(self.client.get('/api/auth/admins', headers=admin2_headers).status_code, 200)

        res_login3 = self.client.post('/api/auth/login', json={
            'email': 'admin3@company.com',
            'password': 'AdminThreePass@123',
        })
        self.assertEqual(res_login3.status_code, 200)
        admin3_headers = {'Authorization': f"Bearer {res_login3.get_json()['token']}"}
        self.assertEqual(self.client.get('/api/auth/users', headers=admin3_headers).status_code, 200)

        # 5. Admin cannot deactivate or demote themselves
        res_self_deact = self.client.patch(
            f"/api/auth/admins/{admin_self_id}",
            headers=self.admin_headers,
            json={'is_active': False},
        )
        self.assertEqual(res_self_deact.status_code, 400)
        self.assertIn('own account', res_self_deact.get_json()['error'].lower())

        res_self_demote = self.client.patch(
            f"/api/auth/users/{admin_self_id}",
            headers=self.admin_headers,
            json={'role': 'SALES_PERSON'},
            
        )
        self.assertEqual(res_self_demote.status_code, 400)

        # Reject non-boolean is_active coercion bypass
        res_bad_bool = self.client.patch(
            f"/api/auth/admins/{admin2_user['id']}",
            headers=self.admin_headers,
            json={'is_active': 'false'},
        )
        self.assertEqual(res_bad_bool.status_code, 400)

        # 6. Admin1 deactivates Admin2 -> Admin2 login & existing JWT are immediately blocked
        res_deact2 = self.client.patch(
            f"/api/auth/admins/{admin2_user['id']}",
            headers=self.admin_headers,
            json={'is_active': False},
        )
        self.assertEqual(res_deact2.status_code, 200)
        self.assertFalse(res_deact2.get_json()['user']['is_active'])
        self.assertNotIn('password_hash', res_deact2.get_json()['user'])

        self.assertEqual(
            self.client.post('/api/auth/login', json={
                'email': 'admin2@company.com',
                'password': 'AdminTwoPass@123',
            }).status_code,
            403,
        )
        # Previously issued token for Admin2 is invalidated
        self.assertEqual(self.client.get('/api/auth/admins', headers=admin2_headers).status_code, 401)

        # Reactivate Admin2 -> login works again
        res_react2 = self.client.patch(
            f"/api/auth/admins/{admin2_user['id']}",
            headers=self.admin_headers,
            json={'is_active': True},
        )
        self.assertEqual(res_react2.status_code, 200)
        self.assertTrue(res_react2.get_json()['user']['is_active'])
        self.assertEqual(
            self.client.post('/api/auth/login', json={
                'email': 'admin2@company.com',
                'password': 'AdminTwoPass@123',
            }).status_code,
            200,
        )

        # 7. Prevent deactivation or demotion of the LAST active Admin via HTTP & transactional guard
        from unittest.mock import patch
        with patch('app.database.users.count_admins', return_value=1):
            res_last_http = self.client.patch(
                f"/api/auth/admins/{admin2_user['id']}",
                headers=self.admin_headers,
                json={'is_active': False},
            )
            self.assertEqual(res_last_http.status_code, 400)
            self.assertIn('only active administrator', res_last_http.get_json()['error'].lower())

        conn = get_connection()
        other_active_admins = []
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM users WHERE role = 'ADMIN' AND is_active = TRUE AND id <> %s",
                    (admin2_user['id'],),
                )
                other_active_admins = [
                    r['id'] if isinstance(r, dict) else r[0] for r in cursor.fetchall()
                ]
                if other_active_admins:
                    cursor.execute(
                        "UPDATE users SET is_active = FALSE WHERE id = ANY(%s)",
                        (other_active_admins,),
                    )
            conn.commit()

            from app.database.users import update_user_safely
            updated, err, status = update_user_safely(
                conn,
                user_id=admin2_user['id'],
                actor_user_id=admin3_user['id'],
                is_active=False,
            )
            self.assertIsNone(updated)
            self.assertEqual(status, 400)
            self.assertIn('only active administrator', err.lower())

            updated_demote, err_demote, status_demote = update_user_safely(
                conn,
                user_id=admin2_user['id'],
                actor_user_id=admin3_user['id'],
                role='SALES_PERSON',
            )
            self.assertIsNone(updated_demote)
            self.assertEqual(status_demote, 400)
            self.assertIn('only active administrator', err_demote.lower())
        finally:
            if other_active_admins:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "UPDATE users SET is_active = TRUE WHERE id = ANY(%s)",
                        (other_active_admins,),
                    )
                conn.commit()
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM users WHERE email = ANY(%s)",
                    (list(test_emails),),
                )
            conn.commit()
            conn.close()


if __name__ == '__main__':
    unittest.main()
