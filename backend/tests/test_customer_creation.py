"""
Unit and integration tests for Customer Creation endpoint (POST /api/customers).
Validates RBAC authorization, required email validation, duplicate prevention,
and automatic accounts record initialization.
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

from app.api.routes import app, get_connection, initialize_database, refresh_runtime_data
from app.database.users import get_user_by_email
from app.services.auth import generate_token


class CustomerCreationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        initialize_database()

        conn = get_connection()
        try:
            admin_user = get_user_by_email(conn, "adminaquafoods@gmail.com")
            sales_user = get_user_by_email(conn, "seeta123@company.com")
            wh_user = get_user_by_email(conn, "ram123@company.com")

            assert admin_user is not None, "Admin user must exist"
            assert sales_user is not None, "Sales user must exist"
            assert wh_user is not None, "Warehouse user must exist"

            cls.admin_token = generate_token(admin_user)
            cls.sales_token = generate_token(sales_user)
            cls.warehouse_token = generate_token(wh_user)
        finally:
            conn.close()

        cls.client = app.test_client()
        cls.created_customer_ids = []

    def tearDown(self):
        # Clean up any created test customers and accounts
        if self.created_customer_ids:
            conn = get_connection()
            try:
                for cid in self.created_customer_ids:
                    conn.execute("DELETE FROM accounts WHERE customer_id = %s", (cid,))
                    conn.execute("DELETE FROM customers WHERE id = %s", (cid,))
                conn.commit()
            finally:
                conn.close()
            self.created_customer_ids.clear()
            refresh_runtime_data()

    def test_create_customer_admin_success(self):
        payload = {
            "name": "Pacific Bay Seafood",
            "email": "orders@pacificbayseafood.com",
            "contact": "Elena Rostova",
            "phone": "+1 (555) 234-5678",
            "address": "123 Ocean Pier, San Francisco, CA",
            "credit_limit": 75000.0,
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertTrue(data["id"].startswith("CUS-"))
        self.assertTrue(data["account_id"].startswith("ACC-"))
        self.assertEqual(data["name"], "Pacific Bay Seafood")
        self.assertEqual(data["email"], "orders@pacificbayseafood.com")
        self.assertEqual(data["credit_limit"], 75000.0)
        self.created_customer_ids.append(data["id"])

        # Direct database verification
        conn = get_connection()
        try:
            cust_row = conn.execute("SELECT * FROM customers WHERE id = %s", (data["id"],)).fetchone()
            self.assertIsNotNone(cust_row)
            self.assertEqual(cust_row["name"], "Pacific Bay Seafood")
            self.assertEqual(cust_row["email"], "orders@pacificbayseafood.com")
            self.assertEqual(cust_row["contact"], "Elena Rostova")
            self.assertEqual(cust_row["status"], "Active")

            acc_row = conn.execute("SELECT * FROM accounts WHERE customer_id = %s", (data["id"],)).fetchone()
            self.assertIsNotNone(acc_row)
            self.assertEqual(acc_row["id"], data["account_id"])
            self.assertEqual(acc_row["customer"], "Pacific Bay Seafood")
            self.assertEqual(float(acc_row["credit_limit"]), 75000.0)
            self.assertEqual(float(acc_row["balance"]), 0.0)
            self.assertEqual(acc_row["status"], "Cleared")
        finally:
            conn.close()

    def test_create_customer_sales_success(self):
        payload = {
            "name": "Golden Tide Wholesalers",
            "email": "procurement@goldentide.com",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.sales_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["name"], "Golden Tide Wholesalers")
        self.assertEqual(data["email"], "procurement@goldentide.com")
        self.assertEqual(data["credit_limit"], 50000.0)
        self.created_customer_ids.append(data["id"])

        # Verify linked account defaulted to 50000.00
        conn = get_connection()
        try:
            acc_row = conn.execute("SELECT * FROM accounts WHERE customer_id = %s", (data["id"],)).fetchone()
            self.assertIsNotNone(acc_row)
            self.assertEqual(float(acc_row["credit_limit"]), 50000.0)
        finally:
            conn.close()

    def test_create_customer_warehouse_forbidden(self):
        payload = {
            "name": "Rogue Harbors",
            "email": "rogue@harbors.com",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.warehouse_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 403)

    def test_create_customer_unauthorized(self):
        payload = {
            "name": "Anonymous Customer",
            "email": "anon@anonymous.com",
        }
        res = self.client.post(
            "/api/customers",
            json=payload,
        )
        self.assertEqual(res.status_code, 401)

    def test_create_customer_missing_name(self):
        payload = {
            "name": "   ",
            "email": "valid@email.com",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("Customer name is required", data.get("error", ""))

    def test_create_customer_missing_email(self):
        payload = {
            "name": "Acme Seafoods",
            "email": "   ",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("Customer email is required", data.get("error", ""))

    def test_create_customer_invalid_email(self):
        payload = {
            "name": "Acme Seafoods",
            "email": "notanemailaddress",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("valid email", data.get("error", "").lower())

    def test_create_customer_duplicate_name(self):
        payload = {
            "name": "blue harbor foods",  # Case-insensitive duplicate of existing customer
            "email": "different@email.com",
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("already exists", data.get("error", "").lower())

    def test_create_customer_duplicate_email(self):
        payload = {
            "name": "New Name Distinct",
            "email": "maya@blueharborfoods.com",  # Duplicate of existing customer email
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("already exists", data.get("error", "").lower())

    def test_create_customer_negative_credit_limit(self):
        payload = {
            "name": "Negative Credit Fish",
            "email": "credit@fish.com",
            "credit_limit": -500,
        }
        res = self.client.post(
            "/api/customers",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json=payload,
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertIn("non-negative", data.get("error", "").lower())


if __name__ == '__main__':
    unittest.main()
