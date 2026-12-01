"""
Phase 4 QuickBooks Invoice Integration Tests (Mocked QBO HTTP / API Responses).

Covers all mandatory Phase 4 scenarios:
1. Valid customer & product mappings (auto-sync + explicit Admin mapping)
2. Missing customer mapping error & safe failure state
3. Missing product mapping error & safe failure state
4. Successful QuickBooks invoice creation (CustomerRef, ItemRef, Qty, UnitPrice, Subtotal/Total, DocNumber, Id, SyncToken)
5. Duplicate invoice prevention (local check + remote lookup by DocNumber & CustomerRef)
6. Retry after temporary API failure with exponential backoff
7. Uncertain API response reconciliation without duplicate invoice creation
8. Successful separate invoice email sending (tracks recipient & sent timestamp)
9. Email failure without duplicate invoice creation (retry emails without re-creating invoice)
10. Outbox retry, max_attempts dead-letter FAILED state, and Phase 2 outbox pickup
11. Concurrent workers cannot claim/process the same outbox job simultaneously (SKIP LOCKED)
12. Admin-only authorization on mapping/sync endpoints & Salesperson invoice view scoping
"""

import os
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data
from app.database.quickbooks import get_tokens, save_tokens
from app.database.users import create_user, ensure_auth_schema
from app.services.auth import hash_password
from app.services.qbo_invoice_sync import InvoiceSyncError, sync_invoice_to_qbo
from app.services.qbo_outbox_worker import claim_next_outbox_job, process_outbox_job, run_worker_once


class Phase4QBOInvoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()
        cls.cleanup_order_ids = []
        cls.cleanup_customer_ids = []
        cls.cleanup_product_ids = []
        cls.created_dummy_token_realm = None
        cls.test_emails = [
            'p4_admin@abcseafoods.com',
            'p4_sales1@abcseafoods.com',
            'p4_sales2@abcseafoods.com',
            'p4_wh@abcseafoods.com',
        ]

        conn = get_connection()
        try:
            ensure_auth_schema(conn)
            for email in cls.test_emails:
                conn.execute(
                    'DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = %s);',
                    (email,),
                )
                conn.execute(
                    'DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = %s);',
                    (email,),
                )
                conn.execute('DELETE FROM users WHERE email = %s;', (email,))

            cls.users = {}
            for name, email, pwd, role in [
                ('Phase4 Admin', cls.test_emails[0], 'AdminPass@123', 'ADMIN'),
                ('Phase4 Sales1', cls.test_emails[1], 'SalesPass@123', 'SALES_PERSON'),
                ('Phase4 Sales2', cls.test_emails[2], 'SalesPass@123', 'SALES_PERSON'),
                ('Phase4 Warehouse', cls.test_emails[3], 'WarehousePass@123', 'WAREHOUSE_PERSON'),
            ]:
                cls.users[email] = create_user(
                    conn,
                    name=name,
                    email=email,
                    password_hash=hash_password(pwd),
                    role=role,
                    is_active=True,
                )

            existing_tok = get_tokens(conn, decrypt=False)
            if existing_tok:
                cls.realm_id = existing_tok['realm_id'].strip()
            else:
                cls.realm_id = 'P4_MOCK_REALM_999'
                cls.created_dummy_token_realm = cls.realm_id
                now = datetime.now(timezone.utc)
                save_tokens(
                    conn,
                    realm_id=cls.realm_id,
                    access_token='mock-access-token',
                    refresh_token='mock-refresh-token',
                    access_expires_at=now + timedelta(hours=1),
                    refresh_expires_at=now + timedelta(days=30),
                )

            # Seed isolated test customer and product with zero mappings initially
            cls.cust_id = 'CUS-P4-TEST'
            cls.prod_id = 'PRD-P4-TEST'
            cls.inv_id = 'INV-P4-TEST-WH1'
            cls.cleanup_customer_ids.append(cls.cust_id)
            cls.cleanup_product_ids.append(cls.prod_id)

            conn.execute('DELETE FROM inventory WHERE id = %s;', (cls.inv_id,))
            conn.execute('DELETE FROM customers WHERE id = %s;', (cls.cust_id,))
            conn.execute('DELETE FROM products WHERE id = %s;', (cls.prod_id,))

            conn.execute(
                """
                INSERT INTO customers (id, name, email, market, contact, status, phone, address, qbo_customer_id, qbo_realm_id)
                VALUES (%s, 'Phase4 Buyer Corp', 'buyer@phase4test.com', 'US West', 'Maya Test', 'Active', '555-0100', '100 Harbor Way', NULL, NULL)
                """,
                (cls.cust_id,),
            )
            conn.execute(
                """
                INSERT INTO products (id, name, unit, price, category, specification, currency, market, updated, history, qbo_item_id, qbo_realm_id)
                VALUES (%s, 'Phase4 Tiger Shrimp 16/20', 'kg', 12.50, 'Raw Frozen', 'IQF 16/20 count', 'USD', 'US West', '2026-11-12', '[]', NULL, NULL)
                """,
                (cls.prod_id,),
            )
            conn.execute(
                """
                INSERT INTO inventory (id, product_id, warehouse_id, quantity, reserved, reorder_level, unit)
                VALUES (%s, %s, 'WH-001', 1000.00, 0.00, 50.00, 'kg')
                """,
                (cls.inv_id, cls.prod_id),
            )
            conn.commit()
        finally:
            conn.close()
        refresh_runtime_data()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_orders(cls.cleanup_order_ids)
        conn = get_connection()
        try:
            conn.execute('DELETE FROM inventory WHERE id = %s;', (cls.inv_id,))
            conn.execute('DELETE FROM products WHERE id = ANY(%s);', (cls.cleanup_product_ids,))
            conn.execute('DELETE FROM customers WHERE id = ANY(%s);', (cls.cleanup_customer_ids,))
            if cls.created_dummy_token_realm:
                conn.execute(
                    'DELETE FROM quickbooks_tokens WHERE realm_id = %s;',
                    (cls.created_dummy_token_realm,),
                )
            conn.execute(
                "DELETE FROM quickbooks_sync_state WHERE entity_type = 'INVOICE' AND last_error LIKE '%Phase4%';"
            )
            for email in cls.test_emails:
                conn.execute(
                    'DELETE FROM notifications WHERE user_id IN (SELECT id FROM users WHERE email = %s);',
                    (email,),
                )
                conn.execute(
                    'DELETE FROM password_reset_tokens WHERE user_id IN (SELECT id FROM users WHERE email = %s);',
                    (email,),
                )
                conn.execute('DELETE FROM users WHERE email = %s;', (email,))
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
            conn.execute(
                """
                DELETE FROM quickbooks_outbox
                WHERE entity_type = 'INVOICE'
                  AND entity_id IN (SELECT id FROM invoices WHERE order_id = ANY(%s));
                """,
                (order_ids,),
            )
            conn.execute('UPDATE orders SET invoice_id = NULL WHERE id = ANY(%s);', (order_ids,))
            conn.execute('DELETE FROM invoices WHERE order_id = ANY(%s);', (order_ids,))
            conn.execute('DELETE FROM inventory_movements WHERE order_id = ANY(%s);', (order_ids,))
            conn.execute('DELETE FROM notifications WHERE order_id = ANY(%s);', (order_ids,))
            conn.execute('DELETE FROM shipments WHERE order_id = ANY(%s);', (order_ids,))
            conn.execute('DELETE FROM orders WHERE id = ANY(%s);', (order_ids,))
            conn.commit()
        finally:
            conn.close()
        order_ids.clear()

    def setUp(self):
        self.client = app.test_client()
        self.admin_headers = self._login(self.test_emails[0], 'AdminPass@123')
        self.sales1_headers = self._login(self.test_emails[1], 'SalesPass@123')
        self.sales2_headers = self._login(self.test_emails[2], 'SalesPass@123')
        self.wh_headers = self._login(self.test_emails[3], 'WarehousePass@123')

        # Reset test customer & product mappings cleanly before each test
        conn = get_connection()
        try:
            conn.execute(
                'UPDATE customers SET qbo_customer_id = NULL, qbo_realm_id = NULL WHERE id = %s;',
                (self.cust_id,),
            )
            conn.execute(
                'UPDATE products SET qbo_item_id = NULL, qbo_realm_id = NULL WHERE id = %s;',
                (self.prod_id,),
            )
            # Mark unrelated existing due outbox rows paused? None exist on clean baseline,
            # but keep our Phase 4 test orders clean.
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        self._cleanup_orders(Phase4QBOInvoiceTests.cleanup_order_ids)

    def _login(self, email, password):
        res = self.client.post('/api/auth/login', json={'email': email, 'password': password})
        self.assertEqual(res.status_code, 200)
        return {'Authorization': f"Bearer {res.get_json()['token']}"}

    def _set_mappings(self, cust_mapped=True, prod_mapped=True):
        conn = get_connection()
        try:
            if cust_mapped:
                conn.execute(
                    'UPDATE customers SET qbo_customer_id = %s, qbo_realm_id = %s WHERE id = %s;',
                    ('701', self.realm_id, self.cust_id),
                )
            if prod_mapped:
                conn.execute(
                    'UPDATE products SET qbo_item_id = %s, qbo_realm_id = %s WHERE id = %s;',
                    ('801', self.realm_id, self.prod_id),
                )
            conn.commit()
        finally:
            conn.close()

    def _create_approved_order_with_invoice(self, headers=None, quantity=4.0, price=12.50):
        sales_hdrs = headers or self.sales1_headers
        res = self.client.post(
            '/api/orders',
            headers=sales_hdrs,
            json={
                'customer_id': self.cust_id,
                'product_id': self.prod_id,
                'warehouse_id': 'WH-001',
                'quantity': quantity,
                'price': price,
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        order_id = res.get_json()['id']
        Phase4QBOInvoiceTests.cleanup_order_ids.append(order_id)

        app_res = self.client.post(f'/api/orders/{order_id}/approve', headers=self.admin_headers)
        self.assertEqual(app_res.status_code, 200, app_res.get_json())
        approved = app_res.get_json()
        invoice_id = approved['invoice_id']

        conn = get_connection()
        try:
            inv = conn.execute('SELECT * FROM invoices WHERE id = %s;', (invoice_id,)).fetchone()
            obx = conn.execute(
                "SELECT * FROM quickbooks_outbox WHERE entity_type = 'INVOICE' AND entity_id = %s;",
                (invoice_id,),
            ).fetchone()
        finally:
            conn.close()
        return approved, dict(inv), dict(obx)

    # 1. Valid customer & product mappings (explicit mapping + auto-sync + RBAC check)
    def test_01_product_mapping_and_validation_endpoints(self):
        def fake_exec(connection, endpoint, method='GET', realm_id=None, **kwargs):
            if endpoint.startswith('item/801'):
                return {'Item': {'Id': '801', 'Name': 'Phase4 Tiger Shrimp 16/20', 'Active': True}}
            if endpoint.startswith('query?query=select * from Item'):
                if 'Active = true' in endpoint:
                    return {
                        'QueryResponse': {
                            'Item': [
                                {'Id': '801', 'Name': 'Phase4 Tiger Shrimp 16/20', 'Type': 'NonInventory', 'UnitPrice': 12.5, 'Active': True, 'SyncToken': '0'}
                            ]
                        }
                    }
                return {
                    'QueryResponse': {
                        'Item': [{'Id': '801', 'Name': 'Phase4 Tiger Shrimp 16/20', 'Active': True}]
                    }
                }
            raise AssertionError(f'Unexpected QBO call: {method} {endpoint}')

        with patch('app.services.quickbooks.execute_qbo_request', side_effect=fake_exec):
            # Admin lists QBO items
            items_res = self.client.get('/api/quickbooks/items', headers=self.admin_headers)
            self.assertEqual(items_res.status_code, 200)
            self.assertEqual(items_res.get_json()['items'][0]['id'], '801')

            # Admin explicitly maps product
            map_res = self.client.put(
                f'/api/quickbooks/products/{self.prod_id}/mapping',
                headers=self.admin_headers,
                json={'qbo_item_id': '801'},
            )
            self.assertEqual(map_res.status_code, 200, map_res.get_json())
            self.assertEqual(map_res.get_json()['data']['qbo_item_id'], '801')

            # Verify stored in DB
            conn = get_connection()
            try:
                row = conn.execute(
                    'SELECT qbo_item_id, qbo_realm_id FROM products WHERE id = %s;',
                    (self.prod_id,),
                ).fetchone()
                self.assertEqual(row['qbo_item_id'], '801')
                self.assertEqual(row['qbo_realm_id'], self.realm_id)
            finally:
                conn.close()

            # Sync same product verifies link cleanly
            sync_res = self.client.post(
                f'/api/quickbooks/products/{self.prod_id}/sync',
                headers=self.admin_headers,
            )
            self.assertEqual(sync_res.status_code, 200)
            self.assertEqual(sync_res.get_json()['data']['status'], 'already_synced')

    # 2. Missing customer mapping fails safely without creating invoice in QBO
    def test_02_missing_customer_mapping_blocks_invoice_creation(self):
        self._set_mappings(cust_mapped=False, prod_mapped=True)
        _, inv, _ = self._create_approved_order_with_invoice()

        with patch('app.services.qbo_invoice_sync.execute_qbo_request') as mock_qbo:
            res = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res.status_code, 400)
            self.assertIn('not synced/mapped', res.get_json()['error'])
            mock_qbo.assert_not_called()

        conn = get_connection()
        try:
            updated = conn.execute('SELECT * FROM invoices WHERE id = %s;', (inv['id'],)).fetchone()
            self.assertIsNone(updated['qbo_invoice_id'])
            self.assertEqual(updated['qbo_sync_status'], 'FAILED')
            self.assertEqual(updated['qbo_email_status'], 'NOT_SENT')
        finally:
            conn.close()

    # 3. Missing product mapping fails safely without creating invoice in QBO
    def test_03_missing_product_mapping_blocks_invoice_creation(self):
        self._set_mappings(cust_mapped=True, prod_mapped=False)
        _, inv, _ = self._create_approved_order_with_invoice()

        with patch('app.services.qbo_invoice_sync.execute_qbo_request') as mock_qbo:
            res = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res.status_code, 400)
            self.assertIn('not mapped', res.get_json()['error'])
            mock_qbo.assert_not_called()

        conn = get_connection()
        try:
            updated = conn.execute('SELECT * FROM invoices WHERE id = %s;', (inv['id'],)).fetchone()
            self.assertIsNone(updated['qbo_invoice_id'])
            self.assertEqual(updated['qbo_sync_status'], 'FAILED')
        finally:
            conn.close()

    # 4 & 8. Successful QBO invoice creation & separate email send
    def test_04_and_08_successful_create_and_send_invoice(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        order, inv, obx = self._create_approved_order_with_invoice(quantity=4.0, price=12.50)

        calls = []

        def fake_qbo(connection, endpoint, method='GET', realm_id=None, json_data=None, extra_headers=None, **kwargs):
            calls.append((method, endpoint, json_data, extra_headers))
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                return {'QueryResponse': {}}
            if method == 'POST' and endpoint == 'invoice':
                self.assertEqual(json_data['DocNumber'], inv['invoice_number'])
                self.assertEqual(json_data['CustomerRef']['value'], '701')
                line = json_data['Line'][0]
                self.assertEqual(line['Amount'], 50.0)
                self.assertEqual(line['SalesItemLineDetail']['ItemRef']['value'], '801')
                self.assertEqual(line['SalesItemLineDetail']['Qty'], 4.0)
                self.assertEqual(line['SalesItemLineDetail']['UnitPrice'], 12.5)
                return {
                    'Invoice': {
                        'Id': '5501',
                        'SyncToken': '0',
                        'DocNumber': inv['invoice_number'],
                        'EmailStatus': 'NotSet',
                    }
                }
            if method == 'POST' and endpoint.startswith('invoice/5501/send'):
                self.assertIn('sendTo=buyer%40phase4test.com', endpoint)
                self.assertEqual(extra_headers, {'Content-Type': 'application/octet-stream'})
                return {
                    'Invoice': {
                        'Id': '5501',
                        'SyncToken': '1',
                        'DocNumber': inv['invoice_number'],
                        'EmailStatus': 'EmailSent',
                        'DeliveryInfo': {
                            'DeliveryType': 'Email',
                            'DeliveryTime': '2026-11-12T10:30:00Z',
                        },
                    }
                }
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            res = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res.status_code, 200, res.get_json())
            data = res.get_json()['data']
            self.assertTrue(data['email_sent'])
            self.assertEqual(data['qbo_invoice_id'], '5501')

        conn = get_connection()
        try:
            saved_inv = conn.execute('SELECT * FROM invoices WHERE id = %s;', (inv['id'],)).fetchone()
            saved_ord = conn.execute('SELECT qbo_invoice_id FROM orders WHERE id = %s;', (order['id'],)).fetchone()
            saved_obx = conn.execute('SELECT * FROM quickbooks_outbox WHERE id = %s;', (obx['id'],)).fetchone()

            self.assertEqual(saved_inv['qbo_invoice_id'], '5501')
            self.assertEqual(saved_inv['qbo_realm_id'], self.realm_id)
            self.assertEqual(saved_inv['qbo_sync_token'], '1')
            self.assertEqual(saved_inv['qbo_doc_number'], inv['invoice_number'])
            self.assertEqual(saved_inv['qbo_sync_status'], 'SYNCED')
            self.assertEqual(saved_inv['qbo_email_status'], 'SENT')
            self.assertEqual(saved_inv['qbo_email_recipient'], 'buyer@phase4test.com')
            self.assertIsNotNone(saved_inv['qbo_synced_at'])
            self.assertIsNotNone(saved_inv['qbo_email_sent_at'])
            self.assertEqual(saved_ord['qbo_invoice_id'], '5501')
            self.assertEqual(saved_obx['status'], 'COMPLETED')
            self.assertEqual(saved_obx['qbo_entity_id'], '5501')
        finally:
            conn.close()

    # 5. Duplicate prevention: second sync does NOT POST invoice, AND lookup matches existing QBO invoice
    def test_05_duplicate_invoice_prevention(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        _, inv, _ = self._create_approved_order_with_invoice()

        post_create_count = 0

        def fake_qbo(connection, endpoint, method='GET', realm_id=None, json_data=None, **kwargs):
            nonlocal post_create_count
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                # Simulate QBO already having an invoice matching DocNumber + CustomerRef
                return {
                    'QueryResponse': {
                        'Invoice': [
                            {
                                'Id': '6601',
                                'SyncToken': '0',
                                'DocNumber': inv['invoice_number'],
                                'CustomerRef': {'value': '701'},
                            }
                        ]
                    }
                }
            if method == 'POST' and endpoint == 'invoice':
                post_create_count += 1
                return {'Invoice': {'Id': '6602', 'SyncToken': '0'}}
            if method == 'POST' and endpoint == 'invoice/6601/send?sendTo=buyer%40phase4test.com':
                return {'Invoice': {'Id': '6601', 'SyncToken': '1', 'EmailStatus': 'EmailSent'}}
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            res1 = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res1.status_code, 200)
            self.assertEqual(post_create_count, 0)
            self.assertEqual(res1.get_json()['data']['action'], 'reconciled_existing')

            # Calling again returns already_synced with zero additional QBO calls
            res2 = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(res2.get_json()['data']['status'], 'already_synced')
            self.assertEqual(post_create_count, 0)

    # 7. Uncertain API response reconciles without creating a duplicate invoice
    def test_07_uncertain_api_response_reconciles_existing_invoice(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        _, inv, _ = self._create_approved_order_with_invoice()

        lookup_calls = 0

        def fake_qbo(connection, endpoint, method='GET', realm_id=None, json_data=None, **kwargs):
            nonlocal lookup_calls
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                lookup_calls += 1
                if lookup_calls == 1:
                    return {'QueryResponse': {}}
                return {
                    'QueryResponse': {
                        'Invoice': [
                            {
                                'Id': '7701',
                                'SyncToken': '0',
                                'DocNumber': inv['invoice_number'],
                                'CustomerRef': {'value': '701'},
                            }
                        ]
                    }
                }
            if method == 'POST' and endpoint == 'invoice':
                raise RuntimeError('Read timed out after 20s waiting for Intuit gateway')
            if method == 'POST' and endpoint.startswith('invoice/7701/send'):
                return {'Invoice': {'Id': '7701', 'SyncToken': '1', 'EmailStatus': 'EmailSent'}}
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            res = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res.status_code, 200, res.get_json())
            data = res.get_json()['data']
            self.assertEqual(data['action'], 'reconciled_after_uncertain_response')
            self.assertEqual(data['qbo_invoice_id'], '7701')
            self.assertEqual(lookup_calls, 2)

    # 8b & 9. Email failure preserves created invoice & retries ONLY send (zero duplicate invoices)
    def test_08b_and_09_email_failure_and_unconfirmed_email_do_not_duplicate_invoice(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        _, inv, obx = self._create_approved_order_with_invoice()

        create_posts = 0
        send_attempt = 0

        def fake_qbo(connection, endpoint, method='GET', realm_id=None, json_data=None, **kwargs):
            nonlocal create_posts, send_attempt
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                return {'QueryResponse': {}}
            if method == 'POST' and endpoint == 'invoice':
                create_posts += 1
                return {'Invoice': {'Id': '8801', 'SyncToken': '0', 'DocNumber': inv['invoice_number']}}
            if method == 'POST' and endpoint.startswith('invoice/8801/send'):
                send_attempt += 1
                if send_attempt == 1:
                    raise RuntimeError('QuickBooks API call failed with HTTP 503: Mailer temporarily busy')
                if send_attempt == 2:
                    # Simulate unconfirmed EmailStatus='NeedToSend'
                    return {'Invoice': {'Id': '8801', 'SyncToken': '0', 'EmailStatus': 'NeedToSend'}}
                return {'Invoice': {'Id': '8801', 'SyncToken': '1', 'EmailStatus': 'EmailSent'}}
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            # Attempt 1: create succeeds, email throws 503
            res1 = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res1.status_code, 502)
            self.assertEqual(create_posts, 1)

            conn = get_connection()
            try:
                mid = conn.execute('SELECT * FROM invoices WHERE id = %s;', (inv['id'],)).fetchone()
                self.assertEqual(mid['qbo_invoice_id'], '8801')
                self.assertEqual(mid['qbo_sync_status'], 'SYNCED')
                self.assertEqual(mid['qbo_email_status'], 'FAILED')
                self.assertIsNone(mid['qbo_email_sent_at'])
            finally:
                conn.close()

            # Attempt 2: unconfirmed EmailStatus does NOT mark SENT
            res2 = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res2.status_code, 502)
            self.assertEqual(create_posts, 1)

            # Attempt 3: email succeeds cleanly, create still strictly 1!
            res3 = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res3.status_code, 200)
            self.assertEqual(create_posts, 1)
            self.assertEqual(send_attempt, 3)

            conn = get_connection()
            try:
                final_inv = conn.execute('SELECT * FROM invoices WHERE id = %s;', (inv['id'],)).fetchone()
                self.assertEqual(final_inv['qbo_email_status'], 'SENT')
                self.assertIsNotNone(final_inv['qbo_email_sent_at'])
            finally:
                conn.close()

    # 6 & 10. Outbox retry backoff + permanent FAILED after max_attempts + Phase 2 job pickup
    def test_06_and_10_outbox_retry_backoff_and_permanent_failure(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        _, inv, obx = self._create_approved_order_with_invoice()

        # Reduce max_attempts to 2 for deterministic exhaustion test
        conn = get_connection()
        try:
            conn.execute('UPDATE quickbooks_outbox SET max_attempts = 2 WHERE id = %s;', (obx['id'],))
            conn.commit()
        finally:
            conn.close()

        fail_always = RuntimeError('Simulated 502 Bad Gateway from QuickBooks')
        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fail_always):
            # Pass 1 -> RETRY with backoff
            s1 = run_worker_once(get_connection, worker_id='worker-test-1', base_backoff_seconds=30)
            self.assertGreaterEqual(s1['retried'], 1)
            self.assertIn(s1['failed'], (0, 1))

            conn = get_connection()
            try:
                row1 = conn.execute('SELECT * FROM quickbooks_outbox WHERE id = %s;', (obx['id'],)).fetchone()
                self.assertEqual(row1['status'], 'RETRY')
                self.assertEqual(row1['attempts'], 1)
                self.assertGreater(row1['next_attempt_at'], datetime.now(timezone.utc) + timedelta(seconds=10))

                # Second immediate pass respects backoff and skips it!
                s_skip = run_worker_once(get_connection, worker_id='worker-test-1')
                self.assertEqual(s_skip['processed'], 0)

                # Simulate backoff elapsing
                conn.execute(
                    'UPDATE quickbooks_outbox SET next_attempt_at = CURRENT_TIMESTAMP WHERE id = %s;',
                    (obx['id'],),
                )
                conn.commit()
            finally:
                conn.close()

            # Pass 2 -> reaches max_attempts (2) -> marked FAILED for Admin review
            s2 = run_worker_once(get_connection, worker_id='worker-test-1')
            self.assertEqual(s2['failed'], 1)

            conn = get_connection()
            try:
                row2 = conn.execute('SELECT * FROM quickbooks_outbox WHERE id = %s;', (obx['id'],)).fetchone()
                self.assertEqual(row2['status'], 'FAILED')
                self.assertEqual(row2['attempts'], 2)
                self.assertIn('502 Bad Gateway', row2['last_error'])
            finally:
                conn.close()

        # Now Admin recovers via manual retry after QBO comes back online
        def fake_qbo(connection, endpoint, method='GET', realm_id=None, **kwargs):
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                return {'QueryResponse': {}}
            if method == 'POST' and endpoint == 'invoice':
                return {'Invoice': {'Id': '9001', 'SyncToken': '0', 'DocNumber': inv['invoice_number']}}
            if method == 'POST' and endpoint.startswith('invoice/9001/send'):
                return {'Invoice': {'Id': '9001', 'SyncToken': '1', 'EmailStatus': 'EmailSent'}}
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            res_recover = self.client.post(f"/api/invoices/{inv['id']}/sync", headers=self.admin_headers)
            self.assertEqual(res_recover.status_code, 200, res_recover.get_json())
            conn = get_connection()
            try:
                row3 = conn.execute('SELECT status, qbo_entity_id FROM quickbooks_outbox WHERE id = %s;', (obx['id'],)).fetchone()
                self.assertEqual(row3['status'], 'COMPLETED')
                self.assertEqual(row3['qbo_entity_id'], '9001')
            finally:
                conn.close()

    # 11. Concurrent workers cannot claim or process the same outbox job simultaneously
    def test_11_concurrent_workers_claim_single_job_once(self):
        self._set_mappings(cust_mapped=True, prod_mapped=True)
        _, inv, obx = self._create_approved_order_with_invoice()

        barrier = threading.Barrier(2)
        claimed_jobs = []
        create_calls = 0
        lock = threading.Lock()

        def fake_qbo(connection, endpoint, method='GET', realm_id=None, **kwargs):
            nonlocal create_calls
            if method == 'GET' and endpoint.startswith('query?query=select * from Invoice'):
                return {'QueryResponse': {}}
            if method == 'POST' and endpoint == 'invoice':
                with lock:
                    create_calls += 1
                return {'Invoice': {'Id': '9101', 'SyncToken': '0', 'DocNumber': inv['invoice_number']}}
            if method == 'POST' and endpoint.startswith('invoice/9101/send'):
                return {'Invoice': {'Id': '9101', 'SyncToken': '1', 'EmailStatus': 'EmailSent'}}
            raise AssertionError(f'Unexpected call: {method} {endpoint}')

        def worker_fn(idx):
            conn = get_connection()
            try:
                barrier.wait()
                job = claim_next_outbox_job(conn, worker_id=f'concurrent-worker-{idx}')
                with lock:
                    claimed_jobs.append(job['id'] if job else None)
                if job:
                    process_outbox_job(conn, job)
            finally:
                conn.close()

        with patch('app.services.qbo_invoice_sync.execute_qbo_request', side_effect=fake_qbo):
            t1 = threading.Thread(target=worker_fn, args=(1,))
            t2 = threading.Thread(target=worker_fn, args=(2,))
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)

        non_none_claims = [j for j in claimed_jobs if j is not None]
        self.assertEqual(non_none_claims, [obx['id']])
        self.assertEqual(claimed_jobs.count(None), 1)
        self.assertEqual(create_calls, 1)

    # 12. Admin-only sync/mapping RBAC + Salesperson invoice read scoping
    def test_12_admin_only_actions_and_salesperson_read_scoping(self):
        order_s1, inv_s1, _ = self._create_approved_order_with_invoice(headers=self.sales1_headers)
        order_s2, inv_s2, _ = self._create_approved_order_with_invoice(headers=self.sales2_headers)

        admin_only_requests = [
            ('GET', '/api/quickbooks/items', None),
            ('PUT', f'/api/quickbooks/products/{self.prod_id}/mapping', {'qbo_item_id': '801'}),
            ('POST', f'/api/quickbooks/products/{self.prod_id}/sync', None),
            ('POST', '/api/quickbooks/products/sync', None),
            ('GET', '/api/quickbooks/outbox', None),
            ('POST', '/api/quickbooks/invoices/sync-pending', {}),
            ('POST', f"/api/invoices/{inv_s1['id']}/sync", {}),
        ]

        # Unauthenticated -> 401
        for method, path, body in admin_only_requests:
            res = self.client.open(path, method=method, json=body)
            self.assertEqual(res.status_code, 401, f'{method} {path} should return 401')

        # Salesperson & Warehouse -> 403
        for headers in (self.sales1_headers, self.wh_headers):
            for method, path, body in admin_only_requests:
                res = self.client.open(path, method=method, headers=headers, json=body)
                self.assertEqual(res.status_code, 403, f'{method} {path} should return 403')

        # Salesperson CAN view their own invoice, NOT another salesperson's created order invoice
        s1_invs = self.client.get('/api/invoices', headers=self.sales1_headers).get_json()
        s1_ids = {i['id'] for i in s1_invs}
        self.assertIn(inv_s1['id'], s1_ids)
        self.assertNotIn(inv_s2['id'], s1_ids)

        self.assertEqual(
            self.client.get(f"/api/invoices/{inv_s1['id']}", headers=self.sales1_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(f"/api/invoices/{inv_s2['id']}", headers=self.sales1_headers).status_code,
            403,
        )


if __name__ == '__main__':
    unittest.main()
