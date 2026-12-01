"""
Phase 6 Step 6.1 Tests: Role-Based Access Control and Scoping for Accounts and Payments.

Verifies:
1. Admin retains full access to accounts, payments, and sync controls.
2. Salespersons get read-only access strictly scoped to assigned customers' accounts and payments.
3. Warehouse persons are denied access to accounts and payments (403 Forbidden) and receive empty lists in master-data.
4. Salesperson attempting to access an unassigned customer's account via GET /api/accounts/<id> receives 403 Forbidden.
5. Salespersons and Warehouse persons cannot trigger QuickBooks payment sync (403 Forbidden).
"""

import unittest
from unittest.mock import patch
from app.api.routes import app, get_connection
from app.services.auth import generate_token


class TestPhase6Step1RbacAccounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

        # Provision test credentials for all 3 roles
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # Ensure test users exist with known roles
                cur.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, role)
                    VALUES
                        ('USR-P6-ADM', 'Phase6 Admin', 'p6_admin@test.com', 'dummy_hash', 'ADMIN'),
                        ('USR-P6-SALES1', 'Phase6 Sales 1', 'p6_sales1@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P6-SALES2', 'Phase6 Sales 2', 'p6_sales2@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P6-WH', 'Phase6 Warehouse', 'p6_wh@test.com', 'dummy_hash', 'WAREHOUSE_PERSON')
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name,
                        email = EXCLUDED.email,
                        role = EXCLUDED.role;
                    """
                )

                # Ensure customer records for testing scoping
                cur.execute(
                    """
                    INSERT INTO customers (id, name, email, market, status)
                    VALUES
                        ('CUS-P6-01', 'P6 Customer 1', 'c1@test.com', 'US East', 'Active'),
                        ('CUS-P6-02', 'P6 Customer 2', 'c2@test.com', 'US West', 'Active')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # Ensure accounts exist for both customers
                cur.execute(
                    """
                    INSERT INTO accounts (id, customer, customer_id, balance, invoiced, paid, credit_limit, status)
                    VALUES
                        ('ACC-P6-01', 'P6 Customer 1', 'CUS-P6-01', 500.0, 1000.0, 500.0, 5000.0, 'Payment due'),
                        ('ACC-P6-02', 'P6 Customer 2', 'CUS-P6-02', 750.0, 1500.0, 750.0, 5000.0, 'Payment due')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # Ensure order created by SALES1 for CUS-P6-01
                cur.execute(
                    """
                    INSERT INTO orders (id, date, customer, customer_id, product, quantity, unit, price, total, status, created_by)
                    VALUES
                        ('ORD-P6-01', '2026-11-13', 'P6 Customer 1', 'CUS-P6-01', 'Vannamei Shrimp', 10, 'kg', 10.0, 100.0, 'Approved', 'USR-P6-SALES1'),
                        ('ORD-P6-02', '2026-11-13', 'P6 Customer 2', 'CUS-P6-02', 'Black Tiger Shrimp', 10, 'kg', 15.0, 150.0, 'Approved', 'USR-P6-SALES2')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # Ensure payment exists for CUS-P6-01 and CUS-P6-02
                cur.execute(
                    """
                    INSERT INTO payments (id, date, customer, customer_id, account_id, amount, status, source)
                    VALUES
                        ('PAY-P6-01', '2026-11-13', 'P6 Customer 1', 'CUS-P6-01', 'ACC-P6-01', 100.0, 'Cleared', 'LOCAL'),
                        ('PAY-P6-02', '2026-11-13', 'P6 Customer 2', 'CUS-P6-02', 'ACC-P6-02', 150.0, 'Cleared', 'LOCAL')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )
            conn.commit()
        finally:
            conn.close()

        # Generate JWT headers
        cls.admin_token = generate_token({'id': 'USR-P6-ADM', 'name': 'Phase6 Admin', 'role': 'ADMIN', 'email': 'p6_admin@test.com'})
        cls.sales1_token = generate_token({'id': 'USR-P6-SALES1', 'name': 'Phase6 Sales 1', 'role': 'SALES_PERSON', 'email': 'p6_sales1@test.com'})
        cls.sales2_token = generate_token({'id': 'USR-P6-SALES2', 'name': 'Phase6 Sales 2', 'role': 'SALES_PERSON', 'email': 'p6_sales2@test.com'})
        cls.wh_token = generate_token({'id': 'USR-P6-WH', 'name': 'Phase6 Warehouse', 'role': 'WAREHOUSE_PERSON', 'email': 'p6_wh@test.com'})

        cls.admin_headers = {'Authorization': f'Bearer {cls.admin_token}'}
        cls.sales1_headers = {'Authorization': f'Bearer {cls.sales1_token}'}
        cls.sales2_headers = {'Authorization': f'Bearer {cls.sales2_token}'}
        cls.wh_headers = {'Authorization': f'Bearer {cls.wh_token}'}

    @classmethod
    def tearDownClass(cls):
        # Clean up test rows
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM payments WHERE id IN ('PAY-P6-01', 'PAY-P6-02');")
                cur.execute("DELETE FROM orders WHERE id IN ('ORD-P6-01', 'ORD-P6-02');")
                cur.execute("DELETE FROM accounts WHERE id IN ('ACC-P6-01', 'ACC-P6-02');")
                cur.execute("DELETE FROM customers WHERE id IN ('CUS-P6-01', 'CUS-P6-02');")
                cur.execute("DELETE FROM users WHERE id IN ('USR-P6-ADM', 'USR-P6-SALES1', 'USR-P6-SALES2', 'USR-P6-WH');")
            conn.commit()
        finally:
            conn.close()

    # 1. Unauthenticated checks
    def test_01_unauthenticated_requests_return_401(self):
        """Unauthenticated requests to /api/accounts and /api/payments must return 401."""
        res_acc = self.client.get('/api/accounts')
        self.assertEqual(res_acc.status_code, 401)

        res_single_acc = self.client.get('/api/accounts/ACC-P6-01')
        self.assertEqual(res_single_acc.status_code, 401)

        res_pay = self.client.get('/api/payments')
        self.assertEqual(res_pay.status_code, 401)

    # 2. Warehouse person access restriction
    def test_02_warehouse_person_cannot_access_accounts_or_payments(self):
        """Warehouse persons must be denied accounts and payment access with 403 Forbidden."""
        res_acc = self.client.get('/api/accounts', headers=self.wh_headers)
        self.assertEqual(res_acc.status_code, 403)
        self.assertIn("Forbidden", res_acc.get_json().get("error", ""))

        res_single_acc = self.client.get('/api/accounts/ACC-P6-01', headers=self.wh_headers)
        self.assertEqual(res_single_acc.status_code, 403)

        res_pay = self.client.get('/api/payments', headers=self.wh_headers)
        self.assertEqual(res_pay.status_code, 403)

    def test_03_warehouse_person_master_data_omits_accounts_and_payments(self):
        """Warehouse persons calling master-data must receive empty accounts and payments lists."""
        res = self.client.get('/api/master-data', headers=self.wh_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data.get('accounts'), [])
        self.assertEqual(data.get('payments'), [])

    # 3. Admin full access
    def test_04_admin_has_full_accounts_and_payments_access(self):
        """Admin must receive all accounts and payments without scoping restrictions."""
        res_acc = self.client.get('/api/accounts', headers=self.admin_headers)
        self.assertEqual(res_acc.status_code, 200)
        account_ids = {a['id'] for a in res_acc.get_json()}
        self.assertIn('ACC-P6-01', account_ids)
        self.assertIn('ACC-P6-02', account_ids)

        res_single = self.client.get('/api/accounts/ACC-P6-01', headers=self.admin_headers)
        self.assertEqual(res_single.status_code, 200)
        self.assertEqual(res_single.get_json()['id'], 'ACC-P6-01')

        res_pay = self.client.get('/api/payments', headers=self.admin_headers)
        self.assertEqual(res_pay.status_code, 200)
        pay_ids = {p['id'] for p in res_pay.get_json()}
        self.assertIn('PAY-P6-01', pay_ids)
        self.assertIn('PAY-P6-02', pay_ids)

        # Admin master-data has full accounts and payments
        res_md = self.client.get('/api/master-data', headers=self.admin_headers)
        self.assertEqual(res_md.status_code, 200)
        md_acc_ids = {a['id'] for a in res_md.get_json().get('accounts', [])}
        self.assertIn('ACC-P6-01', md_acc_ids)
        self.assertIn('ACC-P6-02', md_acc_ids)

    # 4. Salesperson scoped read access
    def test_05_salesperson_only_sees_assigned_customer_accounts(self):
        """Salesperson 1 must only see accounts for assigned customers (CUS-P6-01), not CUS-P6-02."""
        res = self.client.get('/api/accounts', headers=self.sales1_headers)
        self.assertEqual(res.status_code, 200)
        accounts = res.get_json()
        account_ids = {a['id'] for a in accounts}

        # Sales1 created order for CUS-P6-01 -> ACC-P6-01 must be present
        self.assertIn('ACC-P6-01', account_ids)
        # Sales1 did NOT create order for CUS-P6-02 -> ACC-P6-02 must NOT be present
        self.assertNotIn('ACC-P6-02', account_ids)

    def test_06_salesperson_accessing_unassigned_account_returns_403(self):
        """Salesperson 1 attempting to access unassigned ACC-P6-02 must receive 403 Forbidden."""
        # Allowed account -> 200
        res_allowed = self.client.get('/api/accounts/ACC-P6-01', headers=self.sales1_headers)
        self.assertEqual(res_allowed.status_code, 200)

        # Unassigned account -> 403 Forbidden
        res_forbidden = self.client.get('/api/accounts/ACC-P6-02', headers=self.sales1_headers)
        self.assertEqual(res_forbidden.status_code, 403)
        self.assertIn("Forbidden", res_forbidden.get_json().get("error", ""))

    def test_07_salesperson_only_sees_assigned_customer_payments(self):
        """Salesperson 1 must only see payments for assigned customer (PAY-P6-01), not PAY-P6-02."""
        res = self.client.get('/api/payments', headers=self.sales1_headers)
        self.assertEqual(res.status_code, 200)
        payments = res.get_json()
        pay_ids = {p['id'] for p in payments}

        self.assertIn('PAY-P6-01', pay_ids)
        self.assertNotIn('PAY-P6-02', pay_ids)

    def test_08_salesperson_master_data_correctly_scoped(self):
        """Salesperson 1 calling /api/master-data must receive accounts and payments scoped to assigned clients."""
        res = self.client.get('/api/master-data', headers=self.sales1_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()

        acc_ids = {a['id'] for a in data.get('accounts', [])}
        self.assertIn('ACC-P6-01', acc_ids)
        self.assertNotIn('ACC-P6-02', acc_ids)

        pay_ids = {p['id'] for p in data.get('payments', [])}
        self.assertIn('PAY-P6-01', pay_ids)
        self.assertNotIn('PAY-P6-02', pay_ids)

    # 5. Sync permissions
    def test_09_salesperson_and_warehouse_cannot_trigger_payment_sync(self):
        """Only Admin can call payment sync; Salesperson and Warehouse must receive 403."""
        res_sales = self.client.post('/api/quickbooks/payments/sync', headers=self.sales1_headers)
        self.assertEqual(res_sales.status_code, 403)

        res_wh = self.client.post('/api/quickbooks/payments/sync', headers=self.wh_headers)
        self.assertEqual(res_wh.status_code, 403)


if __name__ == '__main__':
    unittest.main()
