import os
import sys
import unittest
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.api.routes import app, get_connection, initialize_database
from app.database.users import ensure_auth_schema, create_user, get_user_by_email
from app.services.auth import generate_token, hash_password


class QBOCustomerAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        app.config['DISABLE_AUTH_FOR_LEGACY_TESTS'] = False
        initialize_database()

        conn = get_connection()
        try:
            ensure_auth_schema(conn)

            # Ensure test users exist
            cls.admin_email = "admin_qbo_test@abcseafoods.com"
            cls.sales_email = "sales_qbo_test@abcseafoods.com"
            cls.warehouse_email = "warehouse_qbo_test@abcseafoods.com"

            for email in [cls.admin_email, cls.sales_email, cls.warehouse_email]:
                conn.execute("DELETE FROM users WHERE email = %s", (email,))
            conn.commit()

            cls.admin_user = create_user(
                conn,
                name="QBO Admin",
                email=cls.admin_email,
                password_hash=hash_password("Pass@123"),
                role="ADMIN",
                is_active=True,
            )
            cls.sales_user = create_user(
                conn,
                name="QBO Sales",
                email=cls.sales_email,
                password_hash=hash_password("Pass@123"),
                role="SALES_PERSON",
                is_active=True,
            )
            cls.warehouse_user = create_user(
                conn,
                name="QBO Warehouse",
                email=cls.warehouse_email,
                password_hash=hash_password("Pass@123"),
                role="WAREHOUSE_PERSON",
                is_active=True,
            )
            conn.commit()
        finally:
            conn.close()

        assert cls.admin_user is not None
        assert cls.sales_user is not None
        assert cls.warehouse_user is not None

        cls.admin_token = generate_token(cls.admin_user)
        cls.sales_token = generate_token(cls.sales_user)
        cls.warehouse_token = generate_token(cls.warehouse_user)

        cls.admin_headers = {"Authorization": f"Bearer {cls.admin_token}"}
        cls.sales_headers = {"Authorization": f"Bearer {cls.sales_token}"}
        cls.warehouse_headers = {"Authorization": f"Bearer {cls.warehouse_token}"}

    def setUp(self):
        self.client = app.test_client()

    def test_01_unauthenticated_requests_denied_401(self):
        """Verify unauthenticated requests to all three customer endpoints return HTTP 401."""
        res_sync_all = self.client.post("/api/quickbooks/customers/sync")
        self.assertEqual(res_sync_all.status_code, 401)
        self.assertIn("error", res_sync_all.get_json())

        res_sync_single = self.client.post("/api/quickbooks/customers/CUS-001/sync")
        self.assertEqual(res_sync_single.status_code, 401)
        self.assertIn("error", res_sync_single.get_json())

        res_get_list = self.client.get("/api/quickbooks/customers")
        self.assertEqual(res_get_list.status_code, 401)
        self.assertIn("error", res_get_list.get_json())

    def test_02_salesperson_role_forbidden_403(self):
        """Verify Salesperson role is denied access (HTTP 403) on all three endpoints."""
        res_sync_all = self.client.post("/api/quickbooks/customers/sync", headers=self.sales_headers)
        self.assertEqual(res_sync_all.status_code, 403)
        self.assertIn("Forbidden", res_sync_all.get_json().get("error", ""))

        res_sync_single = self.client.post(
            "/api/quickbooks/customers/CUS-001/sync", headers=self.sales_headers
        )
        self.assertEqual(res_sync_single.status_code, 403)
        self.assertIn("Forbidden", res_sync_single.get_json().get("error", ""))

        res_get_list = self.client.get("/api/quickbooks/customers", headers=self.sales_headers)
        self.assertEqual(res_get_list.status_code, 403)
        self.assertIn("Forbidden", res_get_list.get_json().get("error", ""))

    def test_03_warehouse_role_forbidden_403(self):
        """Verify Warehouse role is denied access (HTTP 403) on all customer endpoints."""
        res_sync_all = self.client.post("/api/quickbooks/customers/sync", headers=self.warehouse_headers)
        self.assertEqual(res_sync_all.status_code, 403)

        res_sync_single = self.client.post(
            "/api/quickbooks/customers/CUS-001/sync", headers=self.warehouse_headers
        )
        self.assertEqual(res_sync_single.status_code, 403)

        res_get_list = self.client.get("/api/quickbooks/customers", headers=self.warehouse_headers)
        self.assertEqual(res_get_list.status_code, 403)

    def test_04_unknown_customer_id_returns_404(self):
        """Verify syncing a non-existent customer ID returns HTTP 404."""
        response = self.client.post(
            "/api/quickbooks/customers/NON_EXISTENT_ID_999/sync",
            headers=self.admin_headers,
        )
        self.assertEqual(response.status_code, 404)
        data = response.get_json()
        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    @patch("app.api.quickbooks.get_tokens")
    def test_05_disconnected_qbo_returns_400(self, mock_tokens):
        """Verify endpoints return HTTP 400 when QuickBooks is not connected."""
        mock_tokens.return_value = None

        res_sync_all = self.client.post("/api/quickbooks/customers/sync", headers=self.admin_headers)
        self.assertEqual(res_sync_all.status_code, 400)
        self.assertIn("not connected", res_sync_all.get_json()["error"])

        res_sync_single = self.client.post(
            "/api/quickbooks/customers/CUS-001/sync", headers=self.admin_headers
        )
        self.assertEqual(res_sync_single.status_code, 400)
        self.assertIn("not connected", res_sync_single.get_json()["error"])

        res_get_list = self.client.get("/api/quickbooks/customers", headers=self.admin_headers)
        self.assertEqual(res_get_list.status_code, 400)
        self.assertIn("not connected", res_get_list.get_json()["error"])

    @patch("app.api.quickbooks.get_tokens")
    @patch("app.api.quickbooks.sync_all_customers_to_qbo")
    def test_06_admin_sync_all_customers_success_200(self, mock_sync_all, mock_tokens):
        """Verify Admin successfully triggers batch sync and receives aggregated counts."""
        mock_tokens.return_value = {"realm_id": "REALM_TEST_101"}
        mock_sync_all.return_value = {
            "status": "completed",
            "realm_id": "REALM_TEST_101",
            "total": 3,
            "synced": 2,
            "already_synced": 1,
            "ambiguous": 0,
            "inactive_match": 0,
            "failed": 0,
            "details": [
                {"customer_id": "CUS-001", "status": "already_synced"},
                {"customer_id": "CUS-002", "status": "synced"},
                {"customer_id": "CUS-003", "status": "synced"},
            ],
        }

        response = self.client.post("/api/quickbooks/customers/sync", headers=self.admin_headers)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["data"]["total"], 3)
        self.assertEqual(data["data"]["synced"], 2)

    @patch("app.api.quickbooks.get_tokens")
    @patch("app.api.quickbooks.sync_customer_to_qbo")
    def test_07_admin_sync_single_customer_success_200(self, mock_sync_one, mock_tokens):
        """Verify Admin successfully synchronizes a single existing customer."""
        mock_tokens.return_value = {"realm_id": "REALM_TEST_101"}
        mock_sync_one.return_value = {
            "status": "synced",
            "action": "matched_existing",
            "customer_id": "CUS-001",
            "qbo_customer_id": "QBO-8888",
            "qbo_realm_id": "REALM_TEST_101",
            "display_name": "Blue Harbor Foods",
        }

        response = self.client.post(
            "/api/quickbooks/customers/CUS-001/sync", headers=self.admin_headers
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["data"]["qbo_customer_id"], "QBO-8888")

    @patch("app.api.quickbooks.get_tokens")
    @patch("app.api.quickbooks.execute_qbo_request")
    def test_08_admin_get_customers_with_pagination_200(self, mock_exec, mock_tokens):
        """Verify Admin retrieves customer list from QuickBooks with pagination and sanitization."""
        mock_tokens.return_value = {"realm_id": "REALM_TEST_101"}
        mock_exec.return_value = {
            "QueryResponse": {
                "Customer": [
                    {
                        "Id": "QBO-001",
                        "SyncToken": "1",
                        "DisplayName": "Blue Harbor Foods",
                        "CompanyName": "Blue Harbor Foods LLC",
                        "Active": True,
                        "PrimaryEmailAddr": {"Address": "maya@blueharborfoods.com"},
                        "PrimaryPhone": {"FreeFormNumber": "555-0199"},
                        "Balance": 1250.50,
                    }
                ]
            }
        }

        response = self.client.get(
            "/api/quickbooks/customers?limit=10&start_position=1",
            headers=self.admin_headers,
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["customers"][0]["display_name"], "Blue Harbor Foods")
        self.assertEqual(data["customers"][0]["balance"], 1250.50)

    @patch("app.api.quickbooks.get_tokens")
    @patch("app.api.quickbooks.sync_all_customers_to_qbo")
    def test_09_api_error_returns_clean_500_without_secrets(self, mock_sync_all, mock_tokens):
        """Verify unexpected exceptions return clean JSON error without leaking tokens or keys."""
        mock_tokens.return_value = {"realm_id": "REALM_TEST_101"}
        mock_sync_all.side_effect = RuntimeError("Intuit gateway timed out")

        response = self.client.post("/api/quickbooks/customers/sync", headers=self.admin_headers)
        self.assertEqual(response.status_code, 500)
        data = response.get_json()
        self.assertFalse(data["success"])
        self.assertIn("Batch synchronization failed", data["error"])
        # Ensure no token values or secrets leaked
        self.assertNotIn("Bearer", str(data))
        self.assertNotIn("secret", str(data).lower())

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            for email in [cls.admin_email, cls.sales_email, cls.warehouse_email]:
                conn.execute("DELETE FROM users WHERE email = %s", (email,))
            conn.commit()
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()

