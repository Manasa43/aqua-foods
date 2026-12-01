import os
import sys
import unittest
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BACKEND_DIR, '.env'))

from app.database.connection import connect, ensure_schema
from app.database.repository import (
    get_customer_by_id,
    update_customer_qbo_mapping,
)
from app.services.quickbooks import (
    _escape_qbo_query_string,
    find_qbo_customer,
    create_qbo_customer,
    sync_customer_to_qbo,
    sync_all_customers_to_qbo,
)
from app.api.routes import app


class QBOCustomerServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(app.config)
        ensure_schema(self.conn)
        self.conn.commit()

        # Reset customer test records
        self.conn.execute(
            "UPDATE customers SET qbo_customer_id = NULL, qbo_realm_id = NULL WHERE id IN ('CUS-001', 'CUS-002', 'CUS-003')"
        )
        self.conn.commit()
        self.test_realm = "TEST_SANDBOX_REALM_100"

    def tearDown(self):
        try:
            self.conn.execute(
                "UPDATE customers SET qbo_customer_id = NULL, qbo_realm_id = NULL WHERE id IN ('CUS-001', 'CUS-002', 'CUS-003')"
            )
            self.conn.commit()
        except Exception:
            pass
        finally:
            self.conn.close()

    def test_01_escape_qbo_query_string(self):
        """Verify special characters and single quotes are safely escaped for QBO queries."""
        self.assertEqual(_escape_qbo_query_string("Blue Harbor"), "Blue Harbor")
        self.assertEqual(_escape_qbo_query_string("O'Connor Foods"), "O\\'Connor Foods")
        self.assertEqual(_escape_qbo_query_string("Back\\Slash"), "Back\\\\Slash")

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_02_find_qbo_customer_exact_match(self, mock_request):
        """Verify exact match by DisplayName returns status='exact_match'."""
        mock_request.return_value = {
            "QueryResponse": {
                "Customer": [
                    {
                        "Id": "QBO-101",
                        "DisplayName": "Blue Harbor Foods",
                        "Active": True,
                        "PrimaryEmailAddr": {"Address": "maya@blueharborfoods.com"},
                    }
                ]
            }
        }

        result = find_qbo_customer(
            self.conn,
            name="Blue Harbor Foods",
            email="maya@blueharborfoods.com",
            realm_id=self.test_realm,
        )

        self.assertEqual(result["status"], "exact_match")
        self.assertIsNotNone(result["customer"])
        self.assertEqual(result["customer"]["Id"], "QBO-101")

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_03_find_qbo_customer_none(self, mock_request):
        """Verify no matches found returns status='none'."""
        mock_request.return_value = {"QueryResponse": {}}

        result = find_qbo_customer(
            self.conn,
            name="Non-Existent Seafood",
            email="none@nowhere.com",
            realm_id=self.test_realm,
        )

        self.assertEqual(result["status"], "none")
        self.assertIsNone(result["customer"])

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_04_find_qbo_customer_ambiguous_multiple_matches(self, mock_request):
        """Verify multiple name matches return status='ambiguous' without automatic linking."""
        mock_request.return_value = {
            "QueryResponse": {
                "Customer": [
                    {"Id": "QBO-1", "DisplayName": "Coastal Plate Imports", "Active": True},
                    {"Id": "QBO-2", "DisplayName": "Coastal Plate Imports", "Active": True},
                ]
            }
        }

        result = find_qbo_customer(
            self.conn,
            name="Coastal Plate Imports",
            realm_id=self.test_realm,
        )

        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["customer"])
        self.assertEqual(len(result["candidates"]), 2)

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_05_find_qbo_customer_ambiguous_conflicting_email(self, mock_request):
        """Verify matching name with conflicting email returns status='ambiguous'."""
        mock_request.return_value = {
            "QueryResponse": {
                "Customer": [
                    {
                        "Id": "QBO-303",
                        "DisplayName": "Northstar Grocers",
                        "Active": True,
                        "PrimaryEmailAddr": {"Address": "different_person@otherdomain.com"},
                    }
                ]
            }
        }

        result = find_qbo_customer(
            self.conn,
            name="Northstar Grocers",
            email="ethan@northstargrocers.com",
            realm_id=self.test_realm,
        )

        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["customer"])

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_06_find_qbo_customer_inactive_match(self, mock_request):
        """Verify matching inactive customer returns status='inactive_match'."""
        mock_request.return_value = {
            "QueryResponse": {
                "Customer": [
                    {
                        "Id": "QBO-INACTIVE-1",
                        "DisplayName": "Old Inactive Seafood",
                        "Active": False,
                    }
                ]
            }
        }

        result = find_qbo_customer(
            self.conn,
            name="Old Inactive Seafood",
            realm_id=self.test_realm,
        )

        self.assertEqual(result["status"], "inactive_match")
        self.assertIsNotNone(result["customer"])
        self.assertEqual(result["customer"]["Id"], "QBO-INACTIVE-1")

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_07_create_qbo_customer_success(self, mock_request):
        """Verify create_qbo_customer sends valid payload and returns created customer."""
        mock_request.return_value = {
            "Customer": {
                "Id": "QBO-NEW-999",
                "DisplayName": "New Ocean Fisheries",
                "SyncToken": "0",
            }
        }

        customer_data = {
            "name": "New Ocean Fisheries",
            "email": "orders@newocean.com",
            "phone": "+1-555-0199",
            "address": "456 Pier Blvd",
        }

        created = create_qbo_customer(self.conn, customer_data, realm_id=self.test_realm)

        self.assertEqual(created["Id"], "QBO-NEW-999")
        self.assertEqual(created["DisplayName"], "New Ocean Fisheries")

    @patch("app.services.quickbooks.find_qbo_customer")
    @patch("app.services.quickbooks.execute_qbo_request")
    def test_08_create_qbo_customer_handles_6240_duplicate_name(self, mock_request, mock_find):
        """Verify error 6240 is intercepted and safely resolves by linking existing customer."""
        # execute_qbo_request raises 6240 on customer creation
        mock_request.side_effect = RuntimeError(
            "QuickBooks API call failed with HTTP 400: Error 6240 Duplicate Name Exists Error"
        )
        # find_qbo_customer locates the existing record
        mock_find.return_value = {
            "status": "exact_match",
            "customer": {
                "Id": "QBO-RESOLVED-6240",
                "DisplayName": "Duplicate Seafood Co",
                "Active": True,
            },
        }

        customer_data = {"name": "Duplicate Seafood Co"}
        resolved = create_qbo_customer(self.conn, customer_data, realm_id=self.test_realm)

        self.assertEqual(resolved["Id"], "QBO-RESOLVED-6240")

    @patch("app.services.quickbooks.execute_qbo_request")
    def test_09_sync_customer_already_synced_verified(self, mock_request):
        """Verify already mapped customer is verified against QBO and returns already_synced."""
        mock_request.return_value = {
            "Customer": {
                "Id": "QBO-ALREADY-1",
                "DisplayName": "Blue Harbor Foods",
            }
        }

        customer = {
            "id": "CUS-001",
            "name": "Blue Harbor Foods",
            "qbo_customer_id": "QBO-ALREADY-1",
            "qbo_realm_id": self.test_realm,
        }

        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)

        self.assertEqual(res["status"], "already_synced")
        self.assertEqual(res["action"], "verified_existing_link")
        self.assertEqual(res["qbo_customer_id"], "QBO-ALREADY-1")

    @patch("app.services.quickbooks.create_qbo_customer")
    @patch("app.services.quickbooks.find_qbo_customer")
    @patch("app.services.quickbooks.execute_qbo_request")
    def test_10_sync_customer_invalid_saved_id_clears_and_resyncs(
        self, mock_request, mock_find, mock_create
    ):
        """Verify that an invalid/deleted saved ID (404) is cleared and resynced."""
        # 1. Existing ID check fails with 404
        mock_request.side_effect = RuntimeError("QuickBooks API call failed with HTTP 404: Object Not Found")
        # 2. Search returns none
        mock_find.return_value = {"status": "none", "customer": None, "candidates": []}
        # 3. Customer created fresh
        mock_create.return_value = {"Id": "QBO-FRESH-100", "DisplayName": "Blue Harbor Foods"}

        customer = {
            "id": "CUS-001",
            "name": "Blue Harbor Foods",
            "qbo_customer_id": "STALE-DELETED-ID",
            "qbo_realm_id": self.test_realm,
        }

        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)

        self.assertEqual(res["status"], "synced")
        self.assertEqual(res["qbo_customer_id"], "QBO-FRESH-100")

        # Check DB updated
        persisted = get_customer_by_id(self.conn, "CUS-001")
        assert persisted is not None
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted["qbo_customer_id"], "QBO-FRESH-100")
        self.assertEqual(persisted["qbo_realm_id"], self.test_realm)

    @patch("app.services.quickbooks.find_qbo_customer")
    def test_11_sync_customer_matches_existing_and_persists(self, mock_find):
        """Verify unmapped customer that matches existing QBO entity is linked and saved to PostgreSQL."""
        mock_find.return_value = {
            "status": "exact_match",
            "customer": {"Id": "QBO-MATCHED-777", "DisplayName": "Blue Harbor Foods"},
        }

        customer = {
            "id": "CUS-001",
            "name": "Blue Harbor Foods",
            "email": "maya@blueharborfoods.com",
            "qbo_customer_id": None,
            "qbo_realm_id": None,
        }

        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)

        self.assertEqual(res["status"], "synced")
        self.assertEqual(res["action"], "matched_existing")
        self.assertEqual(res["qbo_customer_id"], "QBO-MATCHED-777")

        persisted = get_customer_by_id(self.conn, "CUS-001")
        assert persisted is not None
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted["qbo_customer_id"], "QBO-MATCHED-777")
        self.assertEqual(persisted["qbo_realm_id"], self.test_realm)

    @patch("app.services.quickbooks.find_qbo_customer")
    def test_12_sync_customer_ambiguous_skips_linking(self, mock_find):
        """Verify ambiguous match skips linking and leaves database mapping as NULL."""
        mock_find.return_value = {
            "status": "ambiguous",
            "customer": None,
            "candidates": [{"Id": "1"}, {"Id": "2"}],
            "message": "Multiple candidates found",
        }

        customer = {
            "id": "CUS-002",
            "name": "Northstar Grocers",
            "email": "ethan@northstargrocers.com",
            "qbo_customer_id": None,
            "qbo_realm_id": None,
        }

        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)

        self.assertEqual(res["status"], "ambiguous")
        self.assertEqual(res["action"], "skipped_ambiguous")

        persisted = get_customer_by_id(self.conn, "CUS-002")
        assert persisted is not None
        self.assertIsNotNone(persisted)
        self.assertIsNone(persisted["qbo_customer_id"])
        self.assertIsNone(persisted["qbo_realm_id"])

    @patch("app.services.quickbooks.find_qbo_customer")
    def test_13_sync_customer_handles_api_failure_safely(self, mock_find):
        """Verify API exceptions are caught and returned as clean failure dicts without crashing."""
        mock_find.side_effect = RuntimeError("503 Service Unavailable: Intuit API gateway error")

        customer = {
            "id": "CUS-003",
            "name": "Coastal Plate Imports",
            "email": "sofia@coastalplate.com",
        }

        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)

        self.assertEqual(res["status"], "failed")
        self.assertIn("error", res)
        self.assertIn("503", res["error"])

    @patch("app.services.quickbooks._load_customers")
    @patch("app.services.quickbooks.sync_customer_to_qbo")
    def test_14_sync_all_customers_to_qbo_summary(self, mock_sync_one, mock_load):
        """Verify sync_all_customers_to_qbo aggregates results across all database customers."""
        mock_load.return_value = [
            {"id": "CUS-001", "name": "Blue Harbor Foods", "email": "maya@blueharborfoods.com"},
            {"id": "CUS-002", "name": "Northstar Grocers", "email": "ethan@northstargrocers.com"},
            {"id": "CUS-003", "name": "Coastal Plate Imports", "email": "sofia@coastalplate.com"},
        ]
        mock_sync_one.side_effect = [
            {"status": "synced", "customer_id": "CUS-001"},
            {"status": "already_synced", "customer_id": "CUS-002"},
            {"status": "ambiguous", "customer_id": "CUS-003"},
        ]

        summary = sync_all_customers_to_qbo(self.conn, realm_id=self.test_realm)

        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["synced"], 1)
        self.assertEqual(summary["already_synced"], 1)
        self.assertEqual(summary["ambiguous"], 1)
        self.assertEqual(summary["failed"], 0)
        self.assertEqual(len(summary["details"]), 3)

    @patch("app.services.quickbooks.find_qbo_customer")
    def test_15_sync_customer_inactive_match_requires_admin_approval(self, mock_find):
        """Verify inactive customer match returns status='inactive_match' and is not automatically linked."""
        mock_find.return_value = {
            "status": "inactive_match",
            "customer": {"Id": "QBO-INACTIVE-99", "DisplayName": "Coastal Plate Imports"},
        }
        customer = {
            "id": "CUS-003",
            "name": "Coastal Plate Imports",
            "email": "sofia@coastalplate.com",
        }
        res = sync_customer_to_qbo(self.conn, customer, realm_id=self.test_realm)
        self.assertEqual(res["status"], "inactive_match")
        self.assertEqual(res["action"], "skipped_inactive")
        persisted = get_customer_by_id(self.conn, "CUS-003")
        assert persisted is not None
        self.assertIsNotNone(persisted)
        self.assertIsNone(persisted["qbo_customer_id"])


if __name__ == '__main__':
    unittest.main()

