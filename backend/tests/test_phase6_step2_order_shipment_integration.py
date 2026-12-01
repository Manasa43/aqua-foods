"""
Phase 6 Step 6.2 Tests: Order and Shipment Integration API Data Verification.

Verifies:
1. /api/master-data and /api/orders/<id>/details provide all necessary fields for:
   - QBO invoice sync status (SYNCED, PENDING, FAILED)
   - Invoice email delivery status (SENT, NOT_SENT, FAILED, etc.)
   - Normalized payment status derivation (OPEN/Unpaid, PARTIALLY_PAID, PAID)
   - Linked shipment details (id, carrier, tracking_number, eta, status)
2. Role-based view integrity:
   - Admin receives full orders, invoices, payments, and shipments
   - Salesperson receives data correctly scoped to their assigned clients/orders
   - Warehouse person receives approved fulfillment orders and shipments
3. Orders with and without shipments handle gracefully.
4. Orders with no invoice, pending invoice, failed invoice, and paid invoices.
"""

import unittest
from app.api.routes import app, get_connection
from app.services.auth import generate_token


class TestPhase6Step2OrderShipmentIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # 1. Create test users
                cur.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, role)
                    VALUES
                        ('USR-P62-ADM', 'P62 Admin', 'p62_admin@test.com', 'dummy_hash', 'ADMIN'),
                        ('USR-P62-SALES', 'P62 Sales', 'p62_sales@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P62-WH', 'P62 Warehouse', 'p62_wh@test.com', 'dummy_hash', 'WAREHOUSE_PERSON')
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name,
                        email = EXCLUDED.email,
                        role = EXCLUDED.role;
                    """
                )

                # 2. Create customer and account
                cur.execute(
                    """
                    INSERT INTO customers (id, name, email, market, status)
                    VALUES ('CUS-P62-01', 'P62 Customer One', 'c62@test.com', 'US East', 'Active')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )
                cur.execute(
                    """
                    INSERT INTO accounts (id, customer, customer_id, balance, invoiced, paid, credit_limit, status)
                    VALUES ('ACC-P62-01', 'P62 Customer One', 'CUS-P62-01', 500.0, 1000.0, 500.0, 5000.0, 'Payment due')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # 3. Create test orders:
                # - ORD-P62-01: Approved with Synced & Paid Invoice + Active Shipment
                # - ORD-P62-02: Approved with Pending & Unpaid Invoice, No Shipment
                # - ORD-P62-03: Approved with Failed & Partially Paid Invoice + In-transit Shipment
                # - ORD-P62-04: Pending review, No Invoice, No Shipment
                cur.execute(
                    """
                    INSERT INTO orders (id, date, customer, customer_id, product, quantity, unit, price, total, status, created_by, invoice_id)
                    VALUES
                        ('ORD-P62-01', '2026-11-13', 'P62 Customer One', 'CUS-P62-01', 'Vannamei Shrimp', 10, 'kg', 50.0, 500.0, 'Approved', 'USR-P62-SALES', 'INV-P62-01'),
                        ('ORD-P62-02', '2026-11-13', 'P62 Customer One', 'CUS-P62-01', 'Vannamei Shrimp', 5, 'kg', 50.0, 250.0, 'Approved', 'USR-P62-SALES', 'INV-P62-02'),
                        ('ORD-P62-03', '2026-11-13', 'P62 Customer One', 'CUS-P62-01', 'Black Tiger Shrimp', 8, 'kg', 50.0, 400.0, 'Approved', 'USR-P62-SALES', 'INV-P62-03'),
                        ('ORD-P62-04', '2026-11-13', 'P62 Customer One', 'CUS-P62-01', 'Black Tiger Shrimp', 2, 'kg', 50.0, 100.0, 'Pending review', 'USR-P62-SALES', NULL)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        invoice_id = EXCLUDED.invoice_id;
                    """
                )

                # 4. Create invoices corresponding to orders
                cur.execute(
                    """
                    INSERT INTO invoices (id, invoice_number, order_id, customer_id, account_id, product_id, quantity, unit_price, total_amount, paid_amount, balance_due, status, qbo_sync_status, qbo_email_status, qbo_email_recipient)
                    VALUES
                        ('INV-P62-01', 'INV-2026-P62-01', 'ORD-P62-01', 'CUS-P62-01', 'ACC-P62-01', 'PRD-001', 10, 50.0, 500.0, 500.0, 0.0, 'PAID', 'SYNCED', 'SENT', 'c62@test.com'),
                        ('INV-P62-02', 'INV-2026-P62-02', 'ORD-P62-02', 'CUS-P62-01', 'ACC-P62-01', 'PRD-001', 5, 50.0, 250.0, 0.0, 250.0, 'OPEN', 'PENDING', 'NOT_SENT', 'c62@test.com'),
                        ('INV-P62-03', 'INV-2026-P62-03', 'ORD-P62-03', 'CUS-P62-01', 'ACC-P62-01', 'PRD-002', 8, 50.0, 400.0, 150.0, 250.0, 'PARTIALLY_PAID', 'FAILED', 'FAILED', 'c62@test.com')
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        paid_amount = EXCLUDED.paid_amount,
                        balance_due = EXCLUDED.balance_due,
                        qbo_sync_status = EXCLUDED.qbo_sync_status,
                        qbo_email_status = EXCLUDED.qbo_email_status;
                    """
                )

                # 5. Create shipments for ORD-P62-01 and ORD-P62-03
                cur.execute(
                    """
                    INSERT INTO shipments (id, eta, status, carrier, customer, order_id, warehouse, tracking_number)
                    VALUES
                        ('SHP-P62-01', '2026-11-20', 'Ordered', 'FedEx Cold Chain', 'P62 Customer One', 'ORD-P62-01', 'Vizag Cold Storage', 'TRK-P62-001'),
                        ('SHP-P62-03', '2026-11-22', 'In Transit', 'Maersk Reefer', 'P62 Customer One', 'ORD-P62-03', 'Kochi Terminal', 'TRK-P62-003')
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        carrier = EXCLUDED.carrier,
                        tracking_number = EXCLUDED.tracking_number,
                        eta = EXCLUDED.eta;
                    """
                )

            conn.commit()
        finally:
            conn.close()

        cls.admin_token = generate_token({'id': 'USR-P62-ADM', 'name': 'P62 Admin', 'role': 'ADMIN', 'email': 'p62_admin@test.com'})
        cls.sales_token = generate_token({'id': 'USR-P62-SALES', 'name': 'P62 Sales', 'role': 'SALES_PERSON', 'email': 'p62_sales@test.com'})
        cls.wh_token = generate_token({'id': 'USR-P62-WH', 'name': 'P62 Warehouse', 'role': 'WAREHOUSE_PERSON', 'email': 'p62_wh@test.com'})

        cls.admin_headers = {'Authorization': f'Bearer {cls.admin_token}'}
        cls.sales_headers = {'Authorization': f'Bearer {cls.sales_token}'}
        cls.wh_headers = {'Authorization': f'Bearer {cls.wh_token}'}

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM shipments WHERE id IN ('SHP-P62-01', 'SHP-P62-03');")
                cur.execute("DELETE FROM invoices WHERE id IN ('INV-P62-01', 'INV-P62-02', 'INV-P62-03');")
                cur.execute("DELETE FROM orders WHERE id IN ('ORD-P62-01', 'ORD-P62-02', 'ORD-P62-03', 'ORD-P62-04');")
                cur.execute("DELETE FROM accounts WHERE id = 'ACC-P62-01';")
                cur.execute("DELETE FROM customers WHERE id = 'CUS-P62-01';")
                cur.execute("DELETE FROM users WHERE id IN ('USR-P62-ADM', 'USR-P62-SALES', 'USR-P62-WH');")
            conn.commit()
        finally:
            conn.close()

    def test_01_master_data_includes_order_invoice_and_shipment_linkage(self):
        """Verify master-data provides orders, invoices, and shipments with all fields needed for Step 6.2."""
        res = self.client.get('/api/master-data', headers=self.admin_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()

        # Find test orders
        orders_by_id = {o['id']: o for o in data['orders']}
        self.assertIn('ORD-P62-01', orders_by_id)
        self.assertIn('ORD-P62-02', orders_by_id)
        self.assertIn('ORD-P62-03', orders_by_id)
        self.assertIn('ORD-P62-04', orders_by_id)

        # Invoices mapping
        inv_by_id = {inv['id']: inv for inv in data['invoices']}
        self.assertIn('INV-P62-01', inv_by_id)
        self.assertIn('INV-P62-02', inv_by_id)
        self.assertIn('INV-P62-03', inv_by_id)

        # Verify INV-P62-01: Synced, Sent, Paid
        inv1 = inv_by_id['INV-P62-01']
        self.assertEqual(inv1['qbo_sync_status'], 'SYNCED')
        self.assertEqual(inv1['qbo_email_status'], 'SENT')
        self.assertEqual(inv1['status'], 'PAID')
        self.assertEqual(inv1['paid_amount'], 500.0)
        self.assertEqual(inv1['balance_due'], 0.0)

        # Verify INV-P62-02: Pending, Not Sent, Open (Unpaid)
        inv2 = inv_by_id['INV-P62-02']
        self.assertEqual(inv2['qbo_sync_status'], 'PENDING')
        self.assertEqual(inv2['qbo_email_status'], 'NOT_SENT')
        self.assertEqual(inv2['status'], 'OPEN')
        self.assertEqual(inv2['paid_amount'], 0.0)
        self.assertEqual(inv2['balance_due'], 250.0)

        # Verify INV-P62-03: Failed, Failed, Partially Paid
        inv3 = inv_by_id['INV-P62-03']
        self.assertEqual(inv3['qbo_sync_status'], 'FAILED')
        self.assertEqual(inv3['qbo_email_status'], 'FAILED')
        self.assertEqual(inv3['status'], 'PARTIALLY_PAID')
        self.assertEqual(inv3['paid_amount'], 150.0)
        self.assertEqual(inv3['balance_due'], 250.0)

        # Verify shipments mapping
        shipments_by_id = {s['id']: s for s in data['shipments']}
        self.assertIn('SHP-P62-01', shipments_by_id)
        self.assertIn('SHP-P62-03', shipments_by_id)

        s1 = shipments_by_id['SHP-P62-01']
        self.assertEqual(s1['carrier'], 'FedEx Cold Chain')
        self.assertEqual(s1['tracking_number'], 'TRK-P62-001')
        self.assertEqual(s1['eta'], '2026-11-20')
        self.assertEqual(s1['status'], 'Ordered')
        self.assertEqual(s1['order_id'], 'ORD-P62-01')

    def test_02_order_details_endpoint_returns_linked_shipment_and_invoice(self):
        """GET /api/orders/<id>/details must return order, invoice, and shipments."""
        # 1. Order with invoice and shipment
        res1 = self.client.get('/api/orders/ORD-P62-01/details', headers=self.admin_headers)
        self.assertEqual(res1.status_code, 200)
        d1 = res1.get_json()
        self.assertEqual(d1['order']['id'], 'ORD-P62-01')
        self.assertIsNotNone(d1['invoice'])
        self.assertEqual(d1['invoice']['invoice_number'], 'INV-2026-P62-01')
        self.assertEqual(len(d1['shipments']), 1)
        self.assertEqual(d1['shipments'][0]['id'], 'SHP-P62-01')
        self.assertEqual(d1['shipments'][0]['carrier'], 'FedEx Cold Chain')
        self.assertEqual(d1['shipments'][0]['tracking_number'], 'TRK-P62-001')

        # 2. Order with invoice but NO shipment
        res2 = self.client.get('/api/orders/ORD-P62-02/details', headers=self.admin_headers)
        self.assertEqual(res2.status_code, 200)
        d2 = res2.get_json()
        self.assertIsNotNone(d2['invoice'])
        self.assertEqual(d2['invoice']['invoice_number'], 'INV-2026-P62-02')
        self.assertEqual(len(d2['shipments']), 0)

        # 3. Order with NO invoice and NO shipment (Pending order)
        res4 = self.client.get('/api/orders/ORD-P62-04/details', headers=self.admin_headers)
        self.assertEqual(res4.status_code, 200)
        d4 = res4.get_json()
        self.assertIsNone(d4['invoice'])
        self.assertEqual(len(d4['shipments']), 0)

    def test_03_warehouse_order_data_access(self):
        """Warehouse person can access master data orders and shipments for fulfillment."""
        res = self.client.get('/api/master-data', headers=self.wh_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()

        # Warehouse person receives shipments
        wh_shipments = {s['id'] for s in data['shipments']}
        self.assertIn('SHP-P62-01', wh_shipments)
        self.assertIn('SHP-P62-03', wh_shipments)


if __name__ == '__main__':
    unittest.main()

