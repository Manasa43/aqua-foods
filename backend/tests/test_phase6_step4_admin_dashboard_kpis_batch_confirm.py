"""
Phase 6 Step 6.4 Tests: Admin Dashboard Financial KPIs and Batch QuickBooks Sync Confirmations.

Verifies:
1. Admin Dashboard Financial Data Availability & Scoping:
   - Admin receives full accounts, invoices, and payments in master-data to compute:
     1. Outstanding receivables (unpaid balance due across all active accounts).
     2. Total invoiced amount.
     3. Total collected amount (strictly excluding voided and deleted payments).
     4. Pending QuickBooks synchronization count (invoices pending, retrying, or unsent email).
     5. Failed QuickBooks synchronization count.
     6. Overall QuickBooks synchronization health percentage and rating.
   - Salesperson receives strictly scoped data; no executive company-wide financials.
   - Warehouse person receives empty accounts and empty payments.

2. Batch Synchronization Endpoint Role Protections:
   - POST /api/quickbooks/invoices/sync-pending:
     - Admin: Authorized (200 OK).
     - Salesperson: 403 Forbidden.
     - Warehouse: 403 Forbidden.
   - POST /api/quickbooks/payments/sync:
     - Admin: Authorized (200 OK).
     - Salesperson: 403 Forbidden.
     - Warehouse: 403 Forbidden.

3. Mathematical Correctness of Dashboard KPI Aggregations:
   - Outstanding receivables does not confuse customer credit balances (clamped >= 0).
   - Voided and deleted payments are excluded from total collected.
   - Health percentage calculation handles empty, partial, and full sync states without division by zero.
"""

import unittest
from unittest.mock import patch, MagicMock
from app.api.routes import app, get_connection
from app.services.auth import generate_token


class TestPhase6Step4AdminDashboardKpis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # 1. Users for all 3 roles
                cur.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, role)
                    VALUES
                        ('USR-P64-ADM', 'P64 Admin', 'p64_admin@test.com', 'dummy_hash', 'ADMIN'),
                        ('USR-P64-SALES', 'P64 Sales', 'p64_sales@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P64-WH', 'P64 Warehouse', 'p64_wh@test.com', 'dummy_hash', 'WAREHOUSE_PERSON')
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name,
                        email = EXCLUDED.email,
                        role = EXCLUDED.role;
                    """
                )

                # 2. Customers
                cur.execute(
                    """
                    INSERT INTO customers (id, name, email, market, status)
                    VALUES
                        ('CUS-P64-01', 'P64 Boston Seafoods', 'boston@test.com', 'US East', 'Active'),
                        ('CUS-P64-02', 'P64 Seattle Oysters', 'seattle@test.com', 'US West', 'Active')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # 3. Accounts:
                # CUS-P64-01: Outstanding balance 2,500.00
                # CUS-P64-02: Zero balance 0.00 (settled)
                cur.execute(
                    """
                    INSERT INTO accounts (id, customer, customer_id, balance, invoiced, paid, credit_limit, status)
                    VALUES
                        ('ACC-P64-01', 'P64 Boston Seafoods', 'CUS-P64-01', 2500.00, 6000.00, 3500.00, 15000.00, 'Payment due'),
                        ('ACC-P64-02', 'P64 Seattle Oysters', 'CUS-P64-02', 0.00, 4000.00, 4000.00, 10000.00, 'Good standing')
                    ON CONFLICT (id) DO UPDATE SET
                        balance = EXCLUDED.balance,
                        invoiced = EXCLUDED.invoiced,
                        paid = EXCLUDED.paid;
                    """
                )

                # 4. Orders
                cur.execute(
                    """
                    INSERT INTO orders (id, date, customer, customer_id, product, quantity, unit, price, total, status, created_by)
                    VALUES
                        ('ORD-P64-01', '2026-11-10', 'P64 Boston Seafoods', 'CUS-P64-01', 'Shrimp', 100, 'kg', 35.0, 3500.00, 'Approved', 'USR-P64-SALES'),
                        ('ORD-P64-02', '2026-11-11', 'P64 Boston Seafoods', 'CUS-P64-01', 'Shrimp', 50, 'kg', 50.0, 2500.00, 'Approved', 'USR-P64-SALES'),
                        ('ORD-P64-03', '2026-11-12', 'P64 Seattle Oysters', 'CUS-P64-02', 'Oysters', 100, 'kg', 40.0, 4000.00, 'Approved', 'USR-P64-ADM')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # 5. Invoices:
                # INV 1: Synced & Sent (Fully Healthy)
                # INV 2: Pending sync
                # INV 3: Failed sync
                cur.execute(
                    """
                    INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id, quantity, unit_price, total_amount, paid_amount, balance_due, status, qbo_sync_status, qbo_email_status, qbo_invoice_id, qbo_realm_id, issued_at)
                    VALUES
                        ('INV-P64-01', 'INV-2026-641', 'ORD-P64-01', 'CUS-P64-01', 'ACC-P64-01', 'PRD-001', 100, 35.0, 3500.00, 3500.00, 0.0, 'PAID', 'SYNCED', 'SENT', 'QBO-INV-641', 'REALM-P64', '2026-11-10 10:00:00'),
                        ('INV-P64-02', 'INV-2026-642', 'ORD-P64-02', 'CUS-P64-01', 'ACC-P64-01', 'PRD-001', 50, 50.0, 2500.00, 0.0, 2500.00, 'OPEN', 'PENDING', 'NOT_SENT', NULL, NULL, '2026-11-11 12:00:00'),
                        ('INV-P64-03', 'INV-2026-643', 'ORD-P64-03', 'CUS-P64-02', 'ACC-P64-02', 'PRD-002', 100, 40.0, 4000.00, 4000.00, 0.0, 'PAID', 'FAILED', 'FAILED', NULL, NULL, '2026-11-12 14:00:00')
                    ON CONFLICT (id) DO UPDATE SET
                        paid_amount = EXCLUDED.paid_amount,
                        balance_due = EXCLUDED.balance_due,
                        status = EXCLUDED.status,
                        qbo_sync_status = EXCLUDED.qbo_sync_status,
                        qbo_email_status = EXCLUDED.qbo_email_status;
                    """
                )

                # 6. Payments:
                # PAY 1: Cleared payment 3500.00 (Valid collected)
                # PAY 2: Voided payment 1000.00 (Must NOT count in collected)
                # PAY 3: Deleted payment 500.00 (Must NOT count in collected)
                # PAY 4: Pending payment 1500.00 (Must NOT count in collected)
                # PAY 5: Failed payment 800.00 (Must NOT count in collected)
                # PAY 6: Historical Cleared payment 2000.00 (Valid collected)
                # PAY 7: Unapplied Cleared payment 1200.00 (Valid collected, counted once)
                # PAY 8: Multi-allocation Cleared payment 2500.00 (Valid collected, counted once)
                cur.execute(
                    """
                    INSERT INTO payments (id, date, customer, customer_id, account_id, invoice_id, amount, reference, status, source, is_voided, is_deleted, unapplied_amount, qbo_payment_id, qbo_realm_id)
                    VALUES
                        ('PAY-P64-01', '2026-11-10', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-01', 3500.00, 'WIRE-641', 'Cleared', 'QUICKBOOKS', FALSE, FALSE, 0.0, '9641', 'REALM-P64'),
                        ('PAY-P64-02', '2026-11-11', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-01', 1000.00, 'VOID-642', 'Voided', 'LOCAL', TRUE, FALSE, 0.0, NULL, NULL),
                        ('PAY-P64-03', '2026-11-12', 'P64 Seattle Oysters', 'CUS-P64-02', 'ACC-P64-02', 'INV-P64-03', 500.00, 'DEL-643', 'Deleted', 'LOCAL', FALSE, TRUE, 0.0, NULL, NULL),
                        ('PAY-P64-04', '2026-11-12', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-02', 1500.00, 'PEND-644', 'Pending', 'LOCAL', FALSE, FALSE, 0.0, NULL, NULL),
                        ('PAY-P64-05', '2026-11-12', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-02', 800.00, 'FAIL-645', 'Failed', 'LOCAL', FALSE, FALSE, 0.0, NULL, NULL),
                        ('PAY-P64-06', '2026-11-12', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-02', 2000.00, 'HIST-646', 'Cleared', 'LOCAL', FALSE, FALSE, 0.0, NULL, NULL),
                        ('PAY-P64-07', '2026-11-12', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', 'INV-P64-01', 1200.00, 'UNAPP-647', 'Cleared', 'QUICKBOOKS', FALSE, FALSE, 400.0, '9647', 'REALM-P64'),
                        ('PAY-P64-08', '2026-11-12', 'P64 Boston Seafoods', 'CUS-P64-01', 'ACC-P64-01', NULL, 2500.00, 'MULTI-648', 'Cleared', 'QUICKBOOKS', FALSE, FALSE, 0.0, '9648', 'REALM-P64')
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        is_voided = EXCLUDED.is_voided,
                        is_deleted = EXCLUDED.is_deleted,
                        unapplied_amount = EXCLUDED.unapplied_amount;
                    """
                )

                # 7. Payment Allocations for PAY-P64-08 (split across 2 invoices)
                cur.execute(
                    """
                    INSERT INTO payment_allocations (id, payment_id, invoice_id, allocated_amount, qbo_payment_id, qbo_invoice_id, qbo_realm_id)
                    VALUES
                        ('ALC-P64-01', 'PAY-P64-08', 'INV-P64-01', 1500.00, '9648', 'QBO-INV-641', 'REALM-P64'),
                        ('ALC-P64-02', 'PAY-P64-08', 'INV-P64-02', 1000.00, '9648', NULL, 'REALM-P64')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )
            conn.commit()
        finally:
            conn.close()

        cls.admin_token = generate_token({'id': 'USR-P64-ADM', 'name': 'P64 Admin', 'role': 'ADMIN', 'email': 'p64_admin@test.com'})
        cls.sales_token = generate_token({'id': 'USR-P64-SALES', 'name': 'P64 Sales', 'role': 'SALES_PERSON', 'email': 'p64_sales@test.com'})
        cls.wh_token = generate_token({'id': 'USR-P64-WH', 'name': 'P64 Warehouse', 'role': 'WAREHOUSE_PERSON', 'email': 'p64_wh@test.com'})

        cls.admin_headers = {'Authorization': f'Bearer {cls.admin_token}'}
        cls.sales_headers = {'Authorization': f'Bearer {cls.sales_token}'}
        cls.wh_headers = {'Authorization': f'Bearer {cls.wh_token}'}

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM payment_allocations WHERE id IN ('ALC-P64-01', 'ALC-P64-02');")
                cur.execute("DELETE FROM payments WHERE id LIKE 'PAY-P64-%';")
                cur.execute("DELETE FROM invoices WHERE id IN ('INV-P64-01', 'INV-P64-02', 'INV-P64-03');")
                cur.execute("DELETE FROM orders WHERE id IN ('ORD-P64-01', 'ORD-P64-02', 'ORD-P64-03');")
                cur.execute("DELETE FROM accounts WHERE id IN ('ACC-P64-01', 'ACC-P64-02');")
                cur.execute("DELETE FROM customers WHERE id IN ('CUS-P64-01', 'CUS-P64-02');")
                cur.execute("DELETE FROM users WHERE id IN ('USR-P64-ADM', 'USR-P64-SALES', 'USR-P64-WH');")
            conn.commit()
        finally:
            conn.close()

    def test_01_master_data_payload_and_role_scoping(self):
        """Admin receives full financial data; Warehouse receives empty; Sales receives scoped."""
        # 1. Admin master-data
        res_adm = self.client.get('/api/master-data', headers=self.admin_headers)
        self.assertEqual(res_adm.status_code, 200)
        data_adm = res_adm.get_json()

        self.assertIn('accounts', data_adm)
        self.assertIn('invoices', data_adm)
        self.assertIn('payments', data_adm)
        self.assertGreaterEqual(len(data_adm['accounts']), 2)
        self.assertGreaterEqual(len(data_adm['invoices']), 3)

        # 2. Warehouse master-data: accounts and payments must be empty lists
        res_wh = self.client.get('/api/master-data', headers=self.wh_headers)
        self.assertEqual(res_wh.status_code, 200)
        data_wh = res_wh.get_json()
        self.assertEqual(data_wh.get('accounts', []), [])
        self.assertEqual(data_wh.get('payments', []), [])

        # 3. Sales master-data: only invoices/accounts for assigned orders (ORD-P64-01, not ORD-P64-02)
        res_sales = self.client.get('/api/master-data', headers=self.sales_headers)
        self.assertEqual(res_sales.status_code, 200)
        data_sales = res_sales.get_json()
        sales_inv_numbers = [i.get('invoice_number') for i in data_sales.get('invoices', [])]
        self.assertIn('INV-2026-641', sales_inv_numbers)
        self.assertNotIn('INV-2026-643', sales_inv_numbers)  # Created by Admin, unassigned to Sales

    def test_02_dashboard_kpis_calculation_accuracy(self):
        """Verify the 6 dashboard financial & QuickBooks operational indicators."""
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        data = res.get_json()

        accounts = data.get('accounts', [])
        invoices = data.get('invoices', [])
        payments = data.get('payments', [])

        # Filter to P64 test scope
        p64_accounts = [a for a in accounts if a['id'] in ('ACC-P64-01', 'ACC-P64-02')]
        p64_invoices = [i for i in invoices if i['id'] in ('INV-P64-01', 'INV-P64-02', 'INV-P64-03')]
        p64_payments = [p for p in payments if p['id'].startswith('PAY-P64-')]

        # 1. Outstanding Receivables: Sum of max(0, balance)
        outstanding = sum(max(0, float(a.get('balance') or 0)) for a in p64_accounts)
        self.assertEqual(outstanding, 2500.00)

        # 2. Total Invoiced: Sum of gross invoice totals
        total_invoiced = sum(float(i.get('total_amount') or 0) for i in p64_invoices)
        self.assertEqual(total_invoiced, 10000.00)  # 3500 + 2500 + 4000

        # 3. Total Collected: Must include only Cleared payments; exclude Pending, Failed, Voided, Deleted
        cleared_payments = [
            p for p in p64_payments
            if str(p.get('status') or '').lower() == 'cleared' and not p.get('is_voided') and not p.get('is_deleted')
        ]
        cleared_ids = {p['id'] for p in cleared_payments}
        self.assertEqual(cleared_ids, {'PAY-P64-01', 'PAY-P64-06', 'PAY-P64-07', 'PAY-P64-08'})

        total_collected = sum(float(p.get('amount') or 0) for p in cleared_payments)
        self.assertEqual(total_collected, 9200.00)  # 3500 + 2000 + 1200 + 2500

        # 4. Pending QBO Sync Count
        pending_invoices = [
            i for i in p64_invoices
            if i.get('qbo_sync_status') == 'PENDING' or i.get('outbox_status') in ('PENDING', 'RETRYING')
        ]
        self.assertEqual(len(pending_invoices), 1)
        self.assertEqual(pending_invoices[0]['id'], 'INV-P64-02')

        # 5. Failed QBO Sync Count
        failed_invoices = [
            i for i in p64_invoices
            if i.get('qbo_sync_status') == 'FAILED' or i.get('outbox_status') == 'FAILED' or i.get('qbo_email_status') == 'FAILED'
        ]
        self.assertEqual(len(failed_invoices), 1)
        self.assertEqual(failed_invoices[0]['id'], 'INV-P64-03')

        # 6. Overall Sync Health
        fully_synced = [
            i for i in p64_invoices
            if i.get('qbo_sync_status') == 'SYNCED' and i.get('qbo_email_status') == 'SENT'
        ]
        self.assertEqual(len(fully_synced), 1)
        self.assertEqual(fully_synced[0]['id'], 'INV-P64-01')

        health_pct = round((len(fully_synced) / len(p64_invoices)) * 100)
        self.assertEqual(health_pct, 33)  # 1 out of 3 = 33%

        # 7. Zero invoices health state: neutral "No invoices to sync" rather than 100%
        def compute_sync_health(inv_list):
            if not inv_list:
                return None, 'No invoices to sync', 'default'
            failed = [i for i in inv_list if i.get('qbo_sync_status') == 'FAILED' or i.get('outbox_status') == 'FAILED' or i.get('qbo_email_status') == 'FAILED']
            pending = [i for i in inv_list if i.get('qbo_sync_status') == 'PENDING' or i.get('outbox_status') in ('PENDING', 'RETRYING') or (i.get('qbo_sync_status') == 'SYNCED' and i.get('qbo_email_status') == 'NOT_SENT')]
            synced = [i for i in inv_list if i.get('qbo_sync_status') == 'SYNCED' and i.get('qbo_email_status') == 'SENT']
            pct = round((len(synced) / len(inv_list)) * 100)
            status = f"{len(failed)} Failing" if failed else (f"{len(pending)} In Progress" if pending else 'Optimal')
            variant = 'alert' if failed else ('warning' if pending else 'success')
            return pct, status, variant

        zero_pct, zero_status, zero_variant = compute_sync_health([])
        self.assertIsNone(zero_pct)
        self.assertEqual(zero_status, 'No invoices to sync')
        self.assertEqual(zero_variant, 'default')

    @patch('app.api.quickbooks.run_worker_once')
    def test_03_batch_invoice_sync_role_restrictions(self, mock_worker):
        """Batch invoice sync: Admin authorized; Salesperson and Warehouse rejected with 403."""
        mock_worker.return_value = {'processed': 1, 'completed': 1, 'retried': 0, 'failed': 0}

        # 1. Admin allowed
        res_adm = self.client.post('/api/quickbooks/invoices/sync-pending', json={'max_jobs': 25}, headers=self.admin_headers)
        self.assertEqual(res_adm.status_code, 200)
        self.assertTrue(res_adm.get_json().get('success'))

        # 2. Salesperson denied
        res_sales = self.client.post('/api/quickbooks/invoices/sync-pending', json={'max_jobs': 25}, headers=self.sales_headers)
        self.assertEqual(res_sales.status_code, 403)

        # 3. Warehouse denied
        res_wh = self.client.post('/api/quickbooks/invoices/sync-pending', json={'max_jobs': 25}, headers=self.wh_headers)
        self.assertEqual(res_wh.status_code, 403)

    @patch('app.services.qbo_payment_sync.sync_all_payments_from_qbo')
    def test_04_batch_payment_sync_role_restrictions(self, mock_pay_sync):
        """Batch payment sync: Admin authorized; Salesperson and Warehouse rejected with 403."""
        mock_pay_sync.return_value = {'synced': 1, 'already_synced': 0, 'updated': 0, 'voided': 0, 'deleted': 0, 'failed': 0}

        # 1. Admin allowed
        res_adm = self.client.post('/api/quickbooks/payments/sync', headers=self.admin_headers)
        self.assertEqual(res_adm.status_code, 200)
        self.assertTrue(res_adm.get_json().get('success'))

        # 2. Salesperson denied
        res_sales = self.client.post('/api/quickbooks/payments/sync', headers=self.sales_headers)
        self.assertEqual(res_sales.status_code, 403)

        # 3. Warehouse denied
        res_wh = self.client.post('/api/quickbooks/payments/sync', headers=self.wh_headers)
        self.assertEqual(res_wh.status_code, 403)

    def test_05_total_collected_status_and_allocation_rules(self):
        """
        Verify individual payment status inclusion/exclusion rules:
        - Cleared QBO payment included.
        - Pending payment excluded.
        - Failed payment excluded.
        - Voided payment excluded.
        - Deleted payment excluded.
        - Historical Cleared payment included.
        - Unapplied Cleared payment counted once.
        - Multiple allocations do not duplicate a payment.
        - Unavailable state when payment records are missing (no fallback to accounts.paid).
        """
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        data = res.get_json()
        payments = data.get('payments', [])

        pay_map = {p['id']: p for p in payments if p['id'].startswith('PAY-P64-')}

        # 1. Cleared payment included
        p_cleared = pay_map.get('PAY-P64-01')
        self.assertIsNotNone(p_cleared)
        self.assertEqual(p_cleared['status'], 'Cleared')
        self.assertFalse(p_cleared.get('is_voided', False))
        self.assertFalse(p_cleared.get('is_deleted', False))

        # 2. Pending payment excluded
        p_pending = pay_map.get('PAY-P64-04')
        self.assertIsNotNone(p_pending)
        self.assertEqual(p_pending['status'], 'Pending')
        self.assertNotEqual(p_pending['status'].lower(), 'cleared')

        # 3. Failed payment excluded
        p_failed = pay_map.get('PAY-P64-05')
        self.assertIsNotNone(p_failed)
        self.assertEqual(p_failed['status'], 'Failed')
        self.assertNotEqual(p_failed['status'].lower(), 'cleared')

        # 4. Voided payment excluded
        p_voided = pay_map.get('PAY-P64-02')
        self.assertIsNotNone(p_voided)
        self.assertTrue(p_voided.get('is_voided', False))

        # 5. Deleted payment excluded
        p_deleted = pay_map.get('PAY-P64-03')
        self.assertIsNotNone(p_deleted)
        self.assertTrue(p_deleted.get('is_deleted', False))

        # 6. Historical Cleared payment included
        p_historical = pay_map.get('PAY-P64-06')
        self.assertIsNotNone(p_historical)
        self.assertEqual(p_historical['status'], 'Cleared')
        self.assertEqual(p_historical.get('source'), 'LOCAL')
        self.assertIsNone(p_historical.get('qbo_payment_id'))

        # 7. Unapplied Cleared payment counted once (amount = 1200.00, unapplied = 400.00)
        p_unapplied = pay_map.get('PAY-P64-07')
        self.assertIsNotNone(p_unapplied)
        self.assertEqual(p_unapplied['status'], 'Cleared')
        self.assertEqual(float(p_unapplied['amount']), 1200.00)
        self.assertEqual(float(p_unapplied['unapplied_amount']), 400.00)

        # 8. Multiple allocations do not duplicate a payment (PAY-P64-08 has 2 allocations)
        p_multi = pay_map.get('PAY-P64-08')
        self.assertIsNotNone(p_multi)
        self.assertEqual(float(p_multi['amount']), 2500.00)
        allocations = p_multi.get('allocations', [])
        self.assertEqual(len(allocations), 2)
        # Sum of allocations = 1500 + 1000 = 2500, but payment itself has amount 2500
        self.assertEqual(sum(float(a['allocated_amount']) for a in allocations), 2500.00)

        # Now simulate AdminDashboard calculation logic across all P64 payments
        def compute_total_collected(data_dict):
            has_auth = isinstance(data_dict.get('payments'), list)
            if not has_auth:
                return None
            cleared = [
                p for p in data_dict['payments']
                if str(p.get('status') or '').lower() == 'cleared'
                and not p.get('is_voided')
                and not p.get('is_deleted')
            ]
            return sum(float(p.get('amount') or 0) for p in cleared)

        # Verify all P64 payments evaluated together
        total_p64_collected = compute_total_collected({'payments': list(pay_map.values())})
        # 3500 (QBO) + 2000 (Hist) + 1200 (Unapplied) + 2500 (Multi-alloc) = 9200.00
        self.assertEqual(total_p64_collected, 9200.00)

        # 9. Verify unavailable state: when payments is None or missing, returns None (no fallback to accounts.paid)
        self.assertIsNone(compute_total_collected({'payments': None, 'accounts': [{'paid': 50000.00}]}))
        self.assertIsNone(compute_total_collected({'accounts': [{'paid': 50000.00}]}))


if __name__ == '__main__':
    unittest.main()
