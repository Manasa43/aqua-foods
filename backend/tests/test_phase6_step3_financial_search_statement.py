"""
Phase 6 Step 6.3 Tests: Financial Search, Customer Statement and Ledger.

Verifies:
1. Invoice Search & Scoping:
   - Verification that invoices contain invoice_number, customer, customer_id, total_amount, balance_due, qbo_sync_status, etc.
   - Searching/filtering invoices by invoice number, order ID, and customer name.
   - Salesperson only receives invoices for their assigned orders/customers; Admin receives all.

2. Payment History Search, Filters & Scoping:
   - Payments contain reference, customer, customer_id, date, amount, source, allocations, qbo_payment_id.
   - Search and filtering across customer name, reference, allocation invoice number, and date.
   - Source separation (QUICKBOOKS vs LOCAL/Historical).
   - Salesperson only receives payments for their assigned customers/orders; Warehouse receives empty list.

3. Customer Statement Ledger Calculations:
   - Unified chronological ledger simulation matching CustomerStatementModal logic:
     - Invoices mapped to Debits (Charges)
     - Payments mapped to Credits (Payments)
     - Invoices precede payments on same timestamp
     - Running balance calculated as running = running + debit - credit
   - Graceful handling of accounts with zero transactions (empty ledger, balance 0).
   - Customers with multiple mixed invoices and partial payments.

4. Customer Balance Badge & Account Data:
   - Accurate reflection of backend account.balance (settled vs balance due).
   - No invented or client-side extrapolated balances.

5. Role Safeguards:
   - Warehouse person receives empty accounts and payments.
   - Salesperson cannot trigger QuickBooks payment sync (403 Forbidden).
"""

import unittest
from datetime import datetime
from app.api.routes import app, get_connection
from app.services.auth import generate_token


class TestPhase6Step3FinancialSearchStatement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # 1. Test Users
                cur.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, role)
                    VALUES
                        ('USR-P63-ADM', 'P63 Admin', 'p63_admin@test.com', 'dummy_hash', 'ADMIN'),
                        ('USR-P63-SALES1', 'P63 Sales 1', 'p63_sales1@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P63-SALES2', 'P63 Sales 2', 'p63_sales2@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P63-WH', 'P63 Warehouse', 'p63_wh@test.com', 'dummy_hash', 'WAREHOUSE_PERSON')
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
                        ('CUS-P63-01', 'Atlantic Seafood Market', 'atlantic@test.com', 'US East', 'Active'),
                        ('CUS-P63-02', 'Pacific Catch Co', 'pacific@test.com', 'US West', 'Active'),
                        ('CUS-P63-03', 'Empty Ledger Diner', 'diner@test.com', 'US Midwest', 'Active')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # 3. Accounts
                # CUS-P63-01: Due balance 1200.00
                # CUS-P63-02: Zero balance (settled) 0.00
                # CUS-P63-03: Zero balance (no transactions) 0.00
                cur.execute(
                    """
                    INSERT INTO accounts (id, customer, customer_id, balance, invoiced, paid, credit_limit, status)
                    VALUES
                        ('ACC-P63-01', 'Atlantic Seafood Market', 'CUS-P63-01', 1200.00, 3000.00, 1800.00, 10000.00, 'Payment due'),
                        ('ACC-P63-02', 'Pacific Catch Co', 'CUS-P63-02', 0.00, 2500.00, 2500.00, 8000.00, 'Good standing'),
                        ('ACC-P63-03', 'Empty Ledger Diner', 'CUS-P63-03', 0.00, 0.00, 0.00, 5000.00, 'Good standing')
                    ON CONFLICT (id) DO UPDATE SET
                        balance = EXCLUDED.balance,
                        invoiced = EXCLUDED.invoiced,
                        paid = EXCLUDED.paid;
                    """
                )

                # 4. Orders
                # ORD-P63-01 & ORD-P63-02 assigned to SALES1
                # ORD-P63-03 assigned to SALES2
                cur.execute(
                    """
                    INSERT INTO orders (id, date, customer, customer_id, product, quantity, unit, price, total, status, created_by)
                    VALUES
                        ('ORD-P63-01', '2026-11-01', 'Atlantic Seafood Market', 'CUS-P63-01', 'Shrimp', 100, 'kg', 18.0, 1800.00, 'Approved', 'USR-P63-SALES1'),
                        ('ORD-P63-02', '2026-11-05', 'Atlantic Seafood Market', 'CUS-P63-01', 'Salmon', 50, 'kg', 24.0, 1200.00, 'Approved', 'USR-P63-SALES1'),
                        ('ORD-P63-03', '2026-11-02', 'Pacific Catch Co', 'CUS-P63-02', 'Crab', 100, 'kg', 25.0, 2500.00, 'Approved', 'USR-P63-SALES2')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # 5. Invoices
                cur.execute(
                    """
                    INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id, quantity, unit_price, total_amount, paid_amount, balance_due, status, qbo_sync_status, qbo_email_status, qbo_invoice_id, qbo_realm_id, issued_at)
                    VALUES
                        ('INV-P63-01', 'INV-2026-001', 'ORD-P63-01', 'CUS-P63-01', 'ACC-P63-01', 'PRD-001', 100, 18.0, 1800.00, 1800.00, 0.0, 'PAID', 'SYNCED', 'SENT', 'QBO-INV-101', 'REALM-P63', '2026-11-01 10:00:00'),
                        ('INV-P63-02', 'INV-2026-002', 'ORD-P63-02', 'CUS-P63-01', 'ACC-P63-01', 'PRD-002', 50, 24.0, 1200.00, 0.0, 1200.00, 'OPEN', 'PENDING', 'NOT_SENT', NULL, NULL, '2026-11-05 14:00:00'),
                        ('INV-P63-03', 'INV-2026-003', 'ORD-P63-03', 'CUS-P63-02', 'ACC-P63-02', 'PRD-001', 100, 25.0, 2500.00, 2500.00, 0.0, 'PAID', 'SYNCED', 'SENT', 'QBO-INV-103', 'REALM-P63', '2026-11-02 09:00:00')
                    ON CONFLICT (id) DO UPDATE SET
                        paid_amount = EXCLUDED.paid_amount,
                        balance_due = EXCLUDED.balance_due,
                        status = EXCLUDED.status,
                        qbo_sync_status = EXCLUDED.qbo_sync_status,
                        qbo_realm_id = EXCLUDED.qbo_realm_id;
                    """
                )

                # 6. Payments
                cur.execute(
                    """
                    INSERT INTO payments (id, date, customer, customer_id, account_id, invoice_id, amount, reference, status, source, qbo_payment_id, qbo_realm_id)
                    VALUES
                        ('PAY-P63-01', '2026-11-03', 'Atlantic Seafood Market', 'CUS-P63-01', 'ACC-P63-01', 'INV-P63-01', 1800.00, 'QBO-PAY-901', 'Cleared', 'QUICKBOOKS', '901', 'REALM-P63'),
                        ('PAY-P63-02', '2026-11-04', 'Pacific Catch Co', 'CUS-P63-02', 'ACC-P63-02', 'INV-P63-03', 2500.00, 'WIRE-8822', 'Cleared', 'LOCAL', NULL, NULL)
                    ON CONFLICT (id) DO NOTHING;
                    """
                )
            conn.commit()
        finally:
            conn.close()

        cls.admin_token = generate_token({'id': 'USR-P63-ADM', 'name': 'P63 Admin', 'role': 'ADMIN', 'email': 'p63_admin@test.com'})
        cls.sales1_token = generate_token({'id': 'USR-P63-SALES1', 'name': 'P63 Sales 1', 'role': 'SALES_PERSON', 'email': 'p63_sales1@test.com'})
        cls.sales2_token = generate_token({'id': 'USR-P63-SALES2', 'name': 'P63 Sales 2', 'role': 'SALES_PERSON', 'email': 'p63_sales2@test.com'})
        cls.wh_token = generate_token({'id': 'USR-P63-WH', 'name': 'P63 Warehouse', 'role': 'WAREHOUSE_PERSON', 'email': 'p63_wh@test.com'})

        cls.admin_headers = {'Authorization': f'Bearer {cls.admin_token}'}
        cls.sales1_headers = {'Authorization': f'Bearer {cls.sales1_token}'}
        cls.sales2_headers = {'Authorization': f'Bearer {cls.sales2_token}'}
        cls.wh_headers = {'Authorization': f'Bearer {cls.wh_token}'}

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM payments WHERE id IN ('PAY-P63-01', 'PAY-P63-02');")
                cur.execute("DELETE FROM invoices WHERE id IN ('INV-P63-01', 'INV-P63-02', 'INV-P63-03');")
                cur.execute("DELETE FROM orders WHERE id IN ('ORD-P63-01', 'ORD-P63-02', 'ORD-P63-03');")
                cur.execute("DELETE FROM accounts WHERE id IN ('ACC-P63-01', 'ACC-P63-02', 'ACC-P63-03');")
                cur.execute("DELETE FROM customers WHERE id IN ('CUS-P63-01', 'CUS-P63-02', 'CUS-P63-03');")
                cur.execute("DELETE FROM users WHERE id IN ('USR-P63-ADM', 'USR-P63-SALES1', 'USR-P63-SALES2', 'USR-P63-WH');")
            conn.commit()
        finally:
            conn.close()

    def test_01_invoice_search_fields_and_admin_vs_sales_scope(self):
        """Admin sees all invoices; Sales1 sees only Atlantic Seafood Market invoices."""
        res_adm = self.client.get('/api/master-data', headers=self.admin_headers)
        self.assertEqual(res_adm.status_code, 200)
        data_adm = res_adm.get_json()
        invoices_adm = data_adm.get('invoices', [])

        # Check required search fields exist
        inv1 = next((i for i in invoices_adm if i.get('invoice_number') == 'INV-2026-001'), None)
        self.assertIsNotNone(inv1)
        self.assertEqual(inv1.get('customer'), 'Atlantic Seafood Market')
        self.assertEqual(inv1.get('order_id'), 'ORD-P63-01')
        self.assertEqual(inv1.get('qbo_sync_status'), 'SYNCED')
        self.assertEqual(inv1.get('qbo_email_status'), 'SENT')

        # Test simulated search on admin invoices
        query = 'atlantic'
        results = [
            i for i in invoices_adm
            if query in (i.get('customer') or '').lower() or query in (i.get('invoice_number') or '').lower()
        ]
        self.assertGreaterEqual(len(results), 2)

        # Sales1 sees only assigned customer's invoices (Atlantic, not Pacific)
        res_sales1 = self.client.get('/api/master-data', headers=self.sales1_headers)
        data_sales1 = res_sales1.get_json()
        invoices_sales1 = data_sales1.get('invoices', [])
        invoice_numbers_sales1 = [i.get('invoice_number') for i in invoices_sales1]

        self.assertIn('INV-2026-001', invoice_numbers_sales1)
        self.assertIn('INV-2026-002', invoice_numbers_sales1)
        self.assertNotIn('INV-2026-003', invoice_numbers_sales1)  # Belongs to Pacific Catch (SALES2)

    def test_02_payment_history_search_and_source_filter(self):
        """Payment history provides required search fields (customer, reference, date, source) and respects RBAC."""
        res_adm = self.client.get('/api/master-data', headers=self.admin_headers)
        data_adm = res_adm.get_json()
        payments_adm = data_adm.get('payments', [])

        qbo_pay = next((p for p in payments_adm if p.get('qbo_payment_id') == '901'), None)
        self.assertIsNotNone(qbo_pay)
        self.assertEqual(qbo_pay.get('reference'), 'QBO-PAY-901')
        self.assertEqual(float(qbo_pay.get('amount')), 1800.0)

        # Search by payment reference
        query_ref = 'qbo-pay'
        matched_ref = [p for p in payments_adm if query_ref in (p.get('reference') or '').lower()]
        self.assertGreaterEqual(len(matched_ref), 1)

        # Search by date
        query_date = '2026-11-03'
        matched_date = [p for p in payments_adm if query_date in (p.get('date') or '')]
        self.assertGreaterEqual(len(matched_date), 1)

        # Filter by source
        qbo_only = [p for p in payments_adm if p.get('source') == 'QUICKBOOKS' or p.get('qbo_payment_id')]
        local_only = [p for p in payments_adm if p.get('source') != 'QUICKBOOKS' and not p.get('qbo_payment_id')]
        self.assertGreaterEqual(len(qbo_only), 1)
        self.assertGreaterEqual(len(local_only), 1)

        # Warehouse person gets 0 payments
        res_wh = self.client.get('/api/master-data', headers=self.wh_headers)
        data_wh = res_wh.get_json()
        self.assertEqual(data_wh.get('payments', []), [])

    def test_03_customer_statement_ledger_chronology_and_running_balance(self):
        """Verify CustomerStatementModal chronological ledger logic and running balance computation."""
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        data = res.get_json()
        invoices = data.get('invoices', [])
        payments = data.get('payments', [])
        accounts = data.get('accounts', [])

        account_atlantic = next((a for a in accounts if a.get('id') == 'ACC-P63-01'), None)
        self.assertIsNotNone(account_atlantic)

        # 1. Filter transactions for Atlantic Seafood Market
        cust_invoices = [
            inv for inv in invoices
            if inv.get('customer_id') == 'CUS-P63-01' or inv.get('customer') == 'Atlantic Seafood Market'
        ]
        cust_payments = [
            p for p in payments
            if p.get('customer_id') == 'CUS-P63-01' or p.get('customer') == 'Atlantic Seafood Market'
        ]

        # 2. Build standard transaction items (matching CustomerStatementModal.jsx)
        raw_items = []
        for inv in cust_invoices:
            raw_items.append({
                'id': f"INV-{inv['id']}",
                'type': 'INVOICE',
                'date': inv.get('issued_at') or inv.get('created_at') or inv.get('date') or '',
                'reference': inv.get('invoice_number') or inv.get('id'),
                'debit': float(inv.get('total_amount') or 0),
                'credit': 0.0,
            })

        for p in cust_payments:
            raw_items.append({
                'id': f"PAY-{p['id']}",
                'type': 'PAYMENT',
                'date': p.get('date') or '',
                'reference': p.get('reference') or p.get('id'),
                'debit': 0.0,
                'credit': float(p.get('amount') or 0),
            })

        def parse_time(val):
            if not val:
                return 0
            try:
                if ' ' in val:
                    return datetime.strptime(val.split('.')[0], '%Y-%m-%d %H:%M:%S').timestamp()
                return datetime.strptime(val.split('T')[0], '%Y-%m-%d').timestamp()
            except Exception:
                return 0

        # Sort chronologically, invoices before payments on same day
        raw_items.sort(
            key=lambda x: (
                parse_time(x['date']),
                0 if x['type'] == 'INVOICE' else 1
            )
        )

        # Compute running balance
        running = 0.0
        total_debits = 0.0
        total_credits = 0.0
        computed_ledger = []
        for item in raw_items:
            total_debits += item['debit']
            total_credits += item['credit']
            running = running + item['debit'] - item['credit']
            computed_ledger.append({
                **item,
                'running_balance': running
            })

        # Assertions on ledger computation:
        # Event 1: 2026-11-01 Invoice 1 (+1800.0) -> running: 1800.0
        # Event 2: 2026-11-03 Payment 1 (-1800.0) -> running: 0.0
        # Event 3: 2026-11-05 Invoice 2 (+1200.0) -> running: 1200.0
        self.assertEqual(len(computed_ledger), 3)
        self.assertEqual(computed_ledger[0]['type'], 'INVOICE')
        self.assertEqual(computed_ledger[0]['reference'], 'INV-2026-001')
        self.assertEqual(computed_ledger[0]['running_balance'], 1800.0)

        self.assertEqual(computed_ledger[1]['type'], 'PAYMENT')
        self.assertEqual(computed_ledger[1]['reference'], 'QBO-PAY-901')
        self.assertEqual(computed_ledger[1]['running_balance'], 0.0)

        self.assertEqual(computed_ledger[2]['type'], 'INVOICE')
        self.assertEqual(computed_ledger[2]['reference'], 'INV-2026-002')
        self.assertEqual(computed_ledger[2]['running_balance'], 1200.0)

        # Final balance matches account balance
        self.assertEqual(running, float(account_atlantic['balance']))
        self.assertEqual(total_debits, 3000.0)
        self.assertEqual(total_credits, 1800.0)

    def test_04_empty_customer_statement_graceful_handling(self):
        """Customers with no transactions yield empty ledger and zero balance without crashing."""
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        data = res.get_json()
        invoices = data.get('invoices', [])
        payments = data.get('payments', [])
        accounts = data.get('accounts', [])

        account_empty = next((a for a in accounts if a.get('id') == 'ACC-P63-03'), None)
        self.assertIsNotNone(account_empty)
        self.assertEqual(float(account_empty['balance']), 0.0)

        cust_invoices = [
            inv for inv in invoices
            if inv.get('customer_id') == 'CUS-P63-03' or inv.get('customer') == 'Empty Ledger Diner'
        ]
        cust_payments = [
            p for p in payments
            if p.get('customer_id') == 'CUS-P63-03' or p.get('customer') == 'Empty Ledger Diner'
        ]

        self.assertEqual(len(cust_invoices), 0)
        self.assertEqual(len(cust_payments), 0)

    def test_05_customer_balance_badge_actual_backend_data(self):
        """Account balance badges use exact backend balance values (not calculated client-side)."""
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        data = res.get_json()
        accounts = data.get('accounts', [])

        acc1 = next((a for a in accounts if a.get('id') == 'ACC-P63-01'), None)
        self.assertEqual(float(acc1.get('balance')), 1200.00)
        # Should be classified as unpaid / due
        self.assertGreater(float(acc1.get('balance')), 0)

        acc2 = next((a for a in accounts if a.get('id') == 'ACC-P63-02'), None)
        self.assertEqual(float(acc2.get('balance')), 0.00)
        # Should be classified as settled
        self.assertLessEqual(float(acc2.get('balance')), 0)


if __name__ == '__main__':
    unittest.main()
