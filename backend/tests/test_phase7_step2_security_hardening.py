"""
Phase 7 Step 7.2: Security Hardening Test Suite.

Verifies:
1. JWT Secret Enforcement:
   - get_jwt_secret() succeeds when JWT_SECRET_KEY is set.
   - get_jwt_secret() raises RuntimeError when JWT_SECRET_KEY is missing or empty.
   - Hardcoded secret fallback is completely eliminated.

2. QuickBooks OAuth CSRF State Protection:
   - /connect generates HMAC-signed state and binds it to HttpOnly session cookie.
   - /callback rejects missing state parameter (400).
   - /callback rejects missing session cookie (400).
   - /callback rejects mismatched state vs cookie (400).
   - /callback rejects expired state (400).
   - /callback rejects replayed/reused state (400).
   - /callback accepts valid matching state and proceeds to token exchange.

3. CORS Configuration:
   - Configurable origins via CORS_ORIGINS.
   - Rejects wildcard with credentials.
   - Defaults to explicit localhost development origins.

4. Authentication Rate Limiting:
   - /api/auth/login throttles excessive attempts with HTTP 429 and Retry-After header.
   - /api/auth/forgot-password throttles excessive attempts with HTTP 429.
   - Prevents email enumeration during password reset.

5. Order Details Authorization:
   - Admin has full access to order details (200).
   - Warehouse person has fulfillment access to order details (200).
   - Salesperson can access assigned customer order details (200).
   - Salesperson is rejected with HTTP 403 Forbidden on unassigned customer orders.
"""

import concurrent.futures
import os
import time
import unittest
from unittest.mock import patch, MagicMock
from flask import json

from app.api.routes import app, get_connection
from app.services.auth import generate_token, get_jwt_secret
from app.services.rate_limiter import clear_rate_limits, is_rate_limited, parse_rate_limit
from app.api.quickbooks import (
    OAUTH_STATE_COOKIE,
    generate_oauth_state,
    validate_oauth_state,
    _sign_oauth_state,
    _consume_oauth_nonce_in_db,
)


class TestPhase7Step2SecurityHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

        # Seed test users and customers for order details scoping
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # Users
                cur.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, role)
                    VALUES
                        ('USR-P72-ADM', 'P72 Admin', 'p72_admin@test.com', 'dummy_hash', 'ADMIN'),
                        ('USR-P72-SALES', 'P72 Sales', 'p72_sales@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P72-SALES2', 'P72 Sales 2', 'p72_sales2@test.com', 'dummy_hash', 'SALES_PERSON'),
                        ('USR-P72-WH', 'P72 Warehouse', 'p72_wh@test.com', 'dummy_hash', 'WAREHOUSE_PERSON')
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name,
                        email = EXCLUDED.email,
                        role = EXCLUDED.role;
                    """
                )

                # Customers
                cur.execute(
                    """
                    INSERT INTO customers (id, name, email, market, status)
                    VALUES
                        ('CUS-P72-01', 'P72 Assigned Seafoods', 'p72_assigned@test.com', 'US East', 'Active'),
                        ('CUS-P72-02', 'P72 Unassigned Oysters', 'p72_unassigned@test.com', 'US West', 'Active')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )

                # Orders:
                # ORD-P72-01: Created by P72 Sales for CUS-P72-01 (assigned to Sales 1)
                # ORD-P72-02: Created by Admin for CUS-P72-02 (unassigned to Sales 1)
                # ORD-P72-03: Created by P72 Sales 2 for CUS-P72-02 (assigned to Sales 2, unassigned to Sales 1)
                cur.execute(
                    """
                    INSERT INTO orders (id, date, customer, customer_id, product, quantity, unit, price, total, status, created_by)
                    VALUES
                        ('ORD-P72-01', '2026-11-13', 'P72 Assigned Seafoods', 'CUS-P72-01', 'Shrimp', 100, 'kg', 25.0, 2500.00, 'Approved', 'USR-P72-SALES'),
                        ('ORD-P72-02', '2026-11-13', 'P72 Unassigned Oysters', 'CUS-P72-02', 'Oysters', 50, 'kg', 40.0, 2000.00, 'Approved', 'USR-P72-ADM'),
                        ('ORD-P72-03', '2026-11-13', 'P72 Unassigned Oysters', 'CUS-P72-02', 'Oysters', 30, 'kg', 40.0, 1200.00, 'Approved', 'USR-P72-SALES2')
                    ON CONFLICT (id) DO NOTHING;
                    """
                )
            conn.commit()
        finally:
            conn.close()

        cls.admin_token = generate_token({'id': 'USR-P72-ADM', 'name': 'P72 Admin', 'email': 'p72_admin@test.com', 'role': 'ADMIN'})
        cls.sales_token = generate_token({'id': 'USR-P72-SALES', 'name': 'P72 Sales', 'email': 'p72_sales@test.com', 'role': 'SALES_PERSON'})
        cls.sales2_token = generate_token({'id': 'USR-P72-SALES2', 'name': 'P72 Sales 2', 'email': 'p72_sales2@test.com', 'role': 'SALES_PERSON'})
        cls.wh_token = generate_token({'id': 'USR-P72-WH', 'name': 'P72 Warehouse', 'email': 'p72_wh@test.com', 'role': 'WAREHOUSE_PERSON'})

        cls.admin_headers = {'Authorization': f'Bearer {cls.admin_token}'}
        cls.sales_headers = {'Authorization': f'Bearer {cls.sales_token}'}
        cls.sales2_headers = {'Authorization': f'Bearer {cls.sales2_token}'}
        cls.wh_headers = {'Authorization': f'Bearer {cls.wh_token}'}

    @classmethod
    def tearDownClass(cls):
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM orders WHERE id LIKE 'ORD-P72-%';")
                cur.execute("DELETE FROM customers WHERE id LIKE 'CUS-P72-%';")
                cur.execute("DELETE FROM users WHERE id LIKE 'USR-P72-%';")
            conn.commit()
        finally:
            conn.close()

    def setUp(self):
        clear_rate_limits()
        self.client.delete_cookie(OAUTH_STATE_COOKIE, path="/api/quickbooks")

    def tearDown(self):
        clear_rate_limits()
        self.client.delete_cookie(OAUTH_STATE_COOKIE, path="/api/quickbooks")

    # =========================================================================
    # 1. JWT Secret Enforcement Tests
    # =========================================================================
    def test_01_jwt_secret_configured_and_retrieved(self):
        """get_jwt_secret() returns the configured secret when set."""
        secret = get_jwt_secret()
        self.assertTrue(len(secret) >= 32)

    def test_02_jwt_secret_missing_raises_runtime_error(self):
        """get_jwt_secret() strictly raises RuntimeError if JWT_SECRET_KEY is empty or missing."""
        with patch.dict('os.environ', {'JWT_SECRET_KEY': ''}, clear=False):
            with self.assertRaises(RuntimeError) as ctx:
                get_jwt_secret()
            self.assertIn("JWT_SECRET_KEY is not configured", str(ctx.exception))

    # =========================================================================
    # 2. QuickBooks OAuth CSRF State Protection Tests
    # =========================================================================
    def test_03_oauth_connect_generates_signed_state_and_cookie(self):
        """GET /api/quickbooks/connect sets secure state cookie and state URL query parameter."""
        with patch('app.api.quickbooks.get_client_credentials', return_value=('CLIENT_ID_TEST', 'CLIENT_SECRET_TEST')):
            res = self.client.get('/api/quickbooks/connect?format=json')
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertIn('auth_url', data)
            self.assertIn('state', data)

            state = data['state']
            self.assertIn(f'state={state}', data['auth_url'])

            # Verify cookie set
            cookie = res.headers.get('Set-Cookie', '')
            self.assertIn(OAUTH_STATE_COOKIE, cookie)
            self.assertIn(state, cookie)
            self.assertIn('HttpOnly', cookie)
            self.assertIn('SameSite=Lax', cookie)

    def test_03a_oauth_connect_url_encodes_params_and_logs_safe_diagnostics(self):
        """GET /api/quickbooks/connect encodes redirect_uri/scope and logs masked diagnostics without secrets or state."""
        from urllib.parse import parse_qs, urlparse

        dev_client_id = 'AB' + ('X' * 44) + 'hKH5'
        secret_val = 'SUPER_SECRET_VALUE_DO_NOT_LOG'
        redirect_uri = 'https://aqua-foods-backend.onrender.com/api/quickbooks/callback'

        with patch('app.api.quickbooks.get_client_credentials', return_value=(dev_client_id, secret_val)):
            with patch.dict(
                os.environ,
                {
                    'QBO_REDIRECT_URI': redirect_uri,
                    'QBO_SCOPE': 'com.intuit.quickbooks.accounting',
                    'QBO_ENVIRONMENT': 'sandbox',
                },
            ):
                with self.assertLogs('aquafoods.api.quickbooks', level='INFO') as log_ctx:
                    res = self.client.get(
                        '/api/quickbooks/connect?format=json',
                        headers={'X-Forwarded-Proto': 'https'},
                    )

        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        auth_url = data['auth_url']
        state = data['state']

        parsed = urlparse(auth_url)
        self.assertEqual(f'{parsed.scheme}://{parsed.netloc}{parsed.path}', 'https://appcenter.intuit.com/connect/oauth2')
        # redirect_uri must be URL-encoded in raw query string
        self.assertIn('redirect_uri=https%3A%2F%2Faqua-foods-backend.onrender.com%2Fapi%2Fquickbooks%2Fcallback', parsed.query)

        qs = parse_qs(parsed.query, strict_parsing=True)
        self.assertEqual(qs.get('client_id'), [dev_client_id])
        self.assertEqual(qs.get('response_type'), ['code'])
        self.assertEqual(qs.get('scope'), ['com.intuit.quickbooks.accounting'])
        self.assertEqual(qs.get('redirect_uri'), [redirect_uri])
        self.assertEqual(qs.get('state'), [state])

        joined_logs = '\n'.join(log_ctx.output)
        self.assertIn('valid=True', joined_logs)
        self.assertIn('client_id_masked=ABXX...hKH5', joined_logs)
        self.assertIn('client_id_length=50', joined_logs)
        self.assertIn(f'redirect_uri={redirect_uri}', joined_logs)
        self.assertIn('redirect_uri_matches_env=True', joined_logs)
        self.assertIn('response_type_code=True', joined_logs)
        self.assertIn('scope=com.intuit.quickbooks.accounting', joined_logs)
        self.assertIn('state_valid=True', joined_logs)
        # Never log full client_id, client_secret, or OAuth state
        self.assertNotIn(dev_client_id, joined_logs)
        self.assertNotIn(secret_val, joined_logs)
        self.assertNotIn(state, joined_logs)

    def test_03b_oauth_connect_rejects_quoted_client_id_and_missing_prod_redirect_uri(self):
        """GET /api/quickbooks/connect rejects quoted client_id and missing QBO_REDIRECT_URI in HTTPS/production."""
        with patch('app.api.quickbooks.get_client_credentials', return_value=('"AB' + ('X' * 47) + '"', 'SECRET')):
            with patch.dict(os.environ, {'QBO_REDIRECT_URI': 'https://aqua-foods-backend.onrender.com/api/quickbooks/callback'}):
                res = self.client.get('/api/quickbooks/connect')
                self.assertEqual(res.status_code, 500)

        with patch('app.api.quickbooks.get_client_credentials', return_value=('AB' + ('X' * 48), 'SECRET')):
            with patch.dict(os.environ, {'QBO_REDIRECT_URI': '', 'APP_ENV': 'production'}):
                res = self.client.get('/api/quickbooks/connect')
                self.assertEqual(res.status_code, 500)

    def test_04_oauth_callback_rejects_missing_state(self):
        """GET /api/quickbooks/callback rejects requests without state parameter."""
        res = self.client.get('/api/quickbooks/callback?code=AUTH_CODE&realmId=123')
        self.assertEqual(res.status_code, 400)
        self.assertIn("Missing OAuth state", res.get_json().get("error", ""))

    def test_05_oauth_callback_rejects_missing_cookie(self):
        """GET /api/quickbooks/callback rejects requests without session cookie."""
        state = generate_oauth_state()
        res = self.client.get(f'/api/quickbooks/callback?code=AUTH_CODE&realmId=123&state={state}')
        self.assertEqual(res.status_code, 400)
        self.assertIn("Missing OAuth state session cookie", res.get_json().get("error", ""))

    def test_06_oauth_callback_rejects_mismatched_state(self):
        """GET /api/quickbooks/callback rejects state not matching session cookie (CSRF)."""
        state_param = generate_oauth_state()
        state_cookie = generate_oauth_state()

        self.client.set_cookie(OAUTH_STATE_COOKIE, state_cookie)
        res = self.client.get(f'/api/quickbooks/callback?code=AUTH_CODE&realmId=123&state={state_param}')
        self.assertEqual(res.status_code, 400)
        self.assertIn("does not match session cookie", res.get_json().get("error", ""))

    def test_07_oauth_callback_rejects_expired_state(self):
        """validate_oauth_state rejects states older than 10 minutes (600s)."""
        nonce = "testnonce12345678"
        expired_ts = int(time.time()) - 700  # 700 seconds ago (> 600s TTL)
        sig = _sign_oauth_state(nonce, expired_ts)
        expired_state = f"{nonce}.{expired_ts}.{sig}"

        is_valid, msg = validate_oauth_state(expired_state, expired_state)
        self.assertFalse(is_valid)
        self.assertIn("expired", msg.lower())

    def test_08_oauth_callback_rejects_replayed_state(self):
        """validate_oauth_state rejects reuse of the exact same nonce."""
        valid_state = generate_oauth_state()

        # First consumption: valid
        is_valid_1, _ = validate_oauth_state(valid_state, valid_state)
        self.assertTrue(is_valid_1)

        # Second consumption: replayed, must fail
        is_valid_2, msg_2 = validate_oauth_state(valid_state, valid_state)
        self.assertFalse(is_valid_2)
        self.assertIn("already been consumed", msg_2)

    def test_08b_oauth_replay_protection_persisted_in_db(self):
        """Consumed OAuth state is persisted in database sync state and prevents replay across restarts."""
        from app.api.quickbooks import _consumed_oauth_states, _consumed_oauth_states_lock
        valid_state = generate_oauth_state()

        # First consumption: valid
        is_valid_1, _ = validate_oauth_state(valid_state, valid_state)
        self.assertTrue(is_valid_1)

        # Simulate server restart by clearing in-memory tracking dict
        with _consumed_oauth_states_lock:
            _consumed_oauth_states.clear()

        # Second consumption after simulated restart: DB persistent check must still reject replay
        is_valid_2, msg_2 = validate_oauth_state(valid_state, valid_state)
        self.assertFalse(is_valid_2)
        self.assertIn("already been consumed", msg_2)

    def test_08c_oauth_replay_db_jsonb_dict_metadata(self):
        """_consume_oauth_nonce_in_db correctly handles PostgreSQL JSONB dict metadata."""
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": {"existing_nonce": time.time()}}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("new_nonce_dict_test", time.time())
            self.assertTrue(success)
            self.assertEqual(msg, "")
            mock_conn.commit.assert_called_once()

    def test_08d_oauth_replay_db_json_string_metadata(self):
        """_consume_oauth_nonce_in_db correctly parses JSON string metadata."""
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": json.dumps({"existing_nonce": time.time()})}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("new_nonce_str_test", time.time())
            self.assertTrue(success)
            self.assertEqual(msg, "")
            mock_conn.commit.assert_called_once()

    def test_08e_oauth_replay_db_malformed_metadata_fails_closed(self):
        """_consume_oauth_nonce_in_db rejects callback fail-closed if metadata is corrupted or non-dict."""
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": "CORRUPTED_JSON_NOT_VALID{{{"}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("new_nonce_malformed", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            mock_conn.rollback.assert_called()

        # Non-dict JSON (e.g. array) also fails closed
        mock_cur.fetchone.return_value = {"metadata": "[1, 2, 3]"}
        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("new_nonce_array", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)

    def test_08f_oauth_replay_db_connection_failure_fails_closed(self):
        """_consume_oauth_nonce_in_db fails closed without exposing DB internals when connection fails."""
        with patch('app.api.quickbooks.get_db_connection', side_effect=Exception("FATAL: connection to 127.0.0.1:5432 failed")):
            success, msg = _consume_oauth_nonce_in_db("nonce_conn_fail", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            # Ensure database host/port/trace details are not exposed to client
            self.assertNotIn("5432", msg)
            self.assertNotIn("127.0.0.1", msg)

    def test_08g_oauth_replay_db_query_failure_fails_closed(self):
        """_consume_oauth_nonce_in_db rolls back and fails closed if query raises an exception."""
        mock_cur = MagicMock()
        mock_cur.execute.side_effect = Exception("Internal database disk error")
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_query_fail", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            self.assertNotIn("disk error", msg)
            mock_conn.rollback.assert_called()

    def test_08h_oauth_replay_same_nonce_submitted_twice(self):
        """validate_oauth_state rejects the exact same nonce submitted sequentially."""
        state = generate_oauth_state()
        valid_1, msg_1 = validate_oauth_state(state, state)
        self.assertTrue(valid_1)
        self.assertEqual(msg_1, "")

        valid_2, msg_2 = validate_oauth_state(state, state)
        self.assertFalse(valid_2)
        self.assertIn("already been consumed", msg_2)

    def test_08i_oauth_replay_concurrent_duplicate_nonce_consumption(self):
        """Concurrent calls with the same nonce allow exactly one success and reject the duplicate."""
        state = generate_oauth_state()
        results = []

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(validate_oauth_state, state, state) for _ in range(2)]
            for f in concurrent.futures.as_completed(futures):
                results.append(f.result())

        successes = [r for r in results if r[0] is True]
        failures = [r for r in results if r[0] is False]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)
        self.assertIn("already been consumed", failures[0][1])

    def test_08j_oauth_replay_initial_nonce_row_creation_when_empty(self):
        """validate_oauth_state safely creates initial row when no OAUTH_NONCE row exists yet."""
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM quickbooks_sync_state WHERE realm_id = 'SYSTEM' AND entity_type = 'OAUTH_NONCE'"
                )
            conn.commit()
        finally:
            conn.close()

        state = generate_oauth_state()
        valid, msg = validate_oauth_state(state, state)
        self.assertTrue(valid)
        self.assertEqual(msg, "")

        # Verify row was created in database
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT metadata FROM quickbooks_sync_state WHERE realm_id = 'SYSTEM' AND entity_type = 'OAUTH_NONCE'"
                )
                row = cur.fetchone()
                self.assertIsNotNone(row)
                raw_meta = row.get("metadata") if isinstance(row, dict) else row[0]
                nonce = state.split(".")[0]
                self.assertIn(nonce, str(raw_meta))
        finally:
            conn.close()

    def test_08k_callback_rejection_when_persistent_replay_unavailable(self):
        """GET /api/quickbooks/callback rejects with 400 when database persistence fails."""
        state = generate_oauth_state()
        self.client.set_cookie(OAUTH_STATE_COOKIE, state)

        with patch('app.api.quickbooks.get_db_connection', side_effect=Exception("Database down")):
            with patch('app.api.quickbooks.requests.post') as mock_token_exchange:
                res = self.client.get(f'/api/quickbooks/callback?code=AUTH_CODE_123&realmId=123&state={state}')
                self.assertEqual(res.status_code, 400)
                data = res.get_json()
                self.assertIn("OAuth authorization state verification failed", data.get("error", ""))
                # Verify Intuit authorization code exchange was NEVER executed
                mock_token_exchange.assert_not_called()

    def test_08l_oauth_replay_null_metadata_rejected(self):
        """_consume_oauth_nonce_in_db rejects NULL metadata in an existing row fail-closed."""
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": None}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_null_meta", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            mock_conn.rollback.assert_called()

    def test_08m_oauth_replay_empty_string_metadata_rejected(self):
        """_consume_oauth_nonce_in_db rejects empty or whitespace string metadata fail-closed."""
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": ""}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_empty_meta", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            mock_conn.rollback.assert_called()

        # Whitespace-only string
        mock_cur.fetchone.return_value = {"metadata": "    "}
        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_ws_meta", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)

    def test_08n_oauth_replay_nan_timestamp_rejected(self):
        """_consume_oauth_nonce_in_db rejects NaN timestamp entries fail-closed."""
        mock_cur = MagicMock()
        # NaN in dict
        mock_cur.fetchone.return_value = {"metadata": {"past_nonce": float("nan")}}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_nan_test", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            mock_conn.rollback.assert_called()

        # NaN in JSON string
        mock_cur.fetchone.return_value = {"metadata": '{"past_nonce": "NaN"}'}
        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_nan_str_test", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)

    def test_08o_oauth_replay_infinity_timestamp_rejected(self):
        """_consume_oauth_nonce_in_db rejects positive and negative infinity timestamps fail-closed."""
        mock_cur = MagicMock()
        # Positive Infinity
        mock_cur.fetchone.return_value = {"metadata": {"past_nonce": float("inf")}}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_pos_inf", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)
            mock_conn.rollback.assert_called()

        # Negative Infinity
        mock_cur.fetchone.return_value = {"metadata": {"past_nonce": float("-inf")}}
        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, msg = _consume_oauth_nonce_in_db("nonce_neg_inf", time.time())
            self.assertFalse(success)
            self.assertIn("OAuth authorization state verification failed", msg)

    def test_08p_advisory_lock_acquired_before_row_initialization(self):
        """Verify pg_advisory_xact_lock is acquired as the first statement before row initialization."""
        from app.api.quickbooks import OAUTH_NONCE_LOCK_KEY
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": "{}"}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            success, _ = _consume_oauth_nonce_in_db("nonce_lock_seq", time.time())
            self.assertTrue(success)

            # Inspect calls to execute
            calls = mock_cur.execute.call_args_list
            self.assertGreaterEqual(len(calls), 4)

            # Call 0 must be advisory xact lock
            sql_0, params_0 = calls[0][0][0], calls[0][0][1]
            self.assertIn("pg_advisory_xact_lock", sql_0)
            self.assertEqual(params_0, (OAUTH_NONCE_LOCK_KEY,))

            # Call 1 must be INSERT ON CONFLICT DO NOTHING
            sql_1 = calls[1][0][0]
            self.assertIn("INSERT INTO quickbooks_sync_state", sql_1)
            self.assertIn("DO NOTHING", sql_1)

            # Call 2 must be SELECT FOR UPDATE
            sql_2 = calls[2][0][0]
            self.assertIn("SELECT metadata FROM quickbooks_sync_state", sql_2)
            self.assertIn("FOR UPDATE", sql_2)

            # Call 3 must be UPDATE
            sql_3 = calls[3][0][0]
            self.assertIn("UPDATE quickbooks_sync_state", sql_3)

            # Final action must be commit
            mock_conn.commit.assert_called_once()

    def test_08q_transaction_commits_before_token_exchange(self):
        """Verify transaction commit occurs before Intuit token exchange in GET /callback."""
        state = generate_oauth_state()
        self.client.set_cookie(OAUTH_STATE_COOKIE, state)

        execution_order = []

        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"metadata": "{}"}
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        def record_commit():
            execution_order.append("db_commit")

        mock_conn.commit.side_effect = record_commit

        def mock_post_impl(*args, **kwargs):
            execution_order.append("intuit_token_exchange")
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "access_token": "mock_at",
                "refresh_token": "mock_rt",
                "expires_in": 3600,
                "x_refresh_token_expires_in": 86400,
            }
            return resp

        with patch('app.api.quickbooks.get_db_connection', return_value=mock_conn):
            with patch('app.api.quickbooks.get_client_credentials', return_value=("id", "secret")):
                with patch('app.api.quickbooks.requests.post', side_effect=mock_post_impl) as mock_post:
                    with patch('app.api.quickbooks.save_tokens') as mock_save:
                        res = self.client.get(f'/api/quickbooks/callback?code=AUTH_CODE_123&realmId=123&state={state}')
                        self.assertEqual(res.status_code, 200)
                        # Verify commit was executed before Intuit token exchange
                        self.assertIn("db_commit", execution_order)
                        self.assertIn("intuit_token_exchange", execution_order)
                        self.assertLess(
                            execution_order.index("db_commit"),
                            execution_order.index("intuit_token_exchange"),
                            "Transaction commit must strictly precede Intuit token exchange"
                        )

    # =========================================================================
    # 3. CORS Configuration Tests
    # =========================================================================
    def test_09_cors_headers_on_api_endpoints(self):
        """API endpoints respond to preflight OPTIONS with configured CORS origins and credentials."""
        res = self.client.open(
            '/api/health',
            method='OPTIONS',
            headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'GET'}
        )
        self.assertIn(res.status_code, (200, 204))
        origin_header = res.headers.get('Access-Control-Allow-Origin')
        self.assertEqual(origin_header, 'http://localhost:5173')
        cred_header = res.headers.get('Access-Control-Allow-Credentials')
        self.assertEqual(cred_header, 'true')

    def test_09b_cors_disallows_untrusted_origin(self):
        """API endpoints reject or omit Access-Control-Allow-Origin for untrusted origins."""
        res = self.client.open(
            '/api/health',
            method='OPTIONS',
            headers={'Origin': 'http://malicious-site.com', 'Access-Control-Request-Method': 'GET'}
        )
        origin_header = res.headers.get('Access-Control-Allow-Origin')
        self.assertNotEqual(origin_header, 'http://malicious-site.com')

    def test_09c_cors_wildcard_strictly_prohibited(self):
        """configure_cors_origins strictly raises ValueError if wildcard '*' is supplied."""
        from app.api.routes import configure_cors_origins
        with self.assertRaises(ValueError) as ctx:
            configure_cors_origins('*')
        self.assertIn("Wildcard '*' origin is strictly prohibited", str(ctx.exception))

        with self.assertRaises(ValueError):
            configure_cors_origins('http://localhost:5173, *')

    def test_09d_cors_defaults_to_explicit_localhost_origins(self):
        """configure_cors_origins defaults to explicit localhost development origins when unset."""
        from app.api.routes import configure_cors_origins
        defaults = configure_cors_origins('')
        self.assertIn('http://localhost:5173', defaults)
        self.assertIn('http://localhost:3000', defaults)
        self.assertNotIn('*', defaults)

    # =========================================================================
    # 4. Rate Limiting Tests
    # =========================================================================
    def test_10_rate_limit_parser(self):
        """parse_rate_limit parses standard strings accurately."""
        self.assertEqual(parse_rate_limit("5/minute"), (5, 60))
        self.assertEqual(parse_rate_limit("10/hour"), (10, 3600))
        self.assertEqual(parse_rate_limit("3/10s"), (3, 10))
        self.assertEqual(parse_rate_limit("10"), (10, 60))

    def test_10b_client_ip_direct_ignores_spoofed_x_forwarded_for(self):
        """When TRUST_PROXY_HEADERS is false (default), get_client_ip ignores spoofed X-Forwarded-For."""
        from app.services.rate_limiter import get_client_ip
        with app.test_request_context('/', headers={'X-Forwarded-For': '198.51.100.1, 203.0.113.2'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}):
            with patch.dict('os.environ', {'TRUST_PROXY_HEADERS': 'false'}):
                ip = get_client_ip()
                self.assertEqual(ip, '127.0.0.1')

    def test_10c_client_ip_trusted_proxy_reads_header(self):
        """When TRUST_PROXY_HEADERS is true, get_client_ip extracts verified reverse proxy client IP."""
        from app.services.rate_limiter import get_client_ip
        with app.test_request_context('/', headers={'X-Forwarded-For': '203.0.113.199, 10.0.0.1'}, environ_base={'REMOTE_ADDR': '10.0.0.1'}):
            with patch.dict('os.environ', {'TRUST_PROXY_HEADERS': 'true'}):
                ip = get_client_ip()
                self.assertEqual(ip, '203.0.113.199')

    def test_11_login_rate_limiting_returns_429(self):
        """POST /api/auth/login returns HTTP 429 when rate limit is exceeded."""
        clear_rate_limits()
        with patch.dict('os.environ', {'AUTH_LOGIN_RATE_LIMIT': '5/minute', 'AUTH_RATE_LIMIT_ENABLED': 'true'}):
            # With 5/minute, 5 requests should pass; 6th should return 429
            for i in range(5):
                res = self.client.post('/api/auth/login', json={'email': 'nobody@test.com', 'password': 'wrong'})
                self.assertEqual(res.status_code, 401)  # Invalid credentials, but handled

            # 6th request: throttled
            res_throttled = self.client.post('/api/auth/login', json={'email': 'nobody@test.com', 'password': 'wrong'})
            self.assertEqual(res_throttled.status_code, 429)
            self.assertIn("Too many requests", res_throttled.get_json().get("error", ""))
            self.assertIn("Retry-After", res_throttled.headers)

    def test_12_forgot_password_rate_limiting_and_anti_enumeration(self):
        """POST /api/auth/forgot-password throttles with 429 and does not enumerate emails."""
        clear_rate_limits()
        with patch.dict('os.environ', {'AUTH_RESET_RATE_LIMIT': '3/minute', 'AUTH_RATE_LIMIT_ENABLED': 'true'}):
            # With 3/minute, 3 requests pass
            for i in range(3):
                res = self.client.post('/api/auth/forgot-password', json={'email': 'nobody@test.com'})
                self.assertEqual(res.status_code, 200)
                self.assertIn("password reset instructions have been sent", res.get_json().get("message", ""))

            # 4th request: throttled with 429
            res_throttled = self.client.post('/api/auth/forgot-password', json={'email': 'nobody@test.com'})
            self.assertEqual(res_throttled.status_code, 429)
            self.assertIn("Too many requests", res_throttled.get_json().get("error", ""))

    # =========================================================================
    # 5. Order Details Authorization Tests
    # =========================================================================
    def test_13_order_details_admin_allowed(self):
        """Admin has full access to view order details for any order."""
        res = self.client.get('/api/orders/ORD-P72-01/details', headers=self.admin_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['order']['id'], 'ORD-P72-01')

        res2 = self.client.get('/api/orders/ORD-P72-02/details', headers=self.admin_headers)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()['order']['id'], 'ORD-P72-02')

    def test_14_order_details_warehouse_allowed(self):
        """Warehouse person has fulfillment access to view order details."""
        res = self.client.get('/api/orders/ORD-P72-01/details', headers=self.wh_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['order']['id'], 'ORD-P72-01')

    def test_15_order_details_salesperson_assigned_allowed(self):
        """Salesperson can access details of their assigned customer order."""
        res = self.client.get('/api/orders/ORD-P72-01/details', headers=self.sales_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['order']['id'], 'ORD-P72-01')

    def test_16_order_details_salesperson_unassigned_denied(self):
        """Salesperson is rejected with HTTP 403 Forbidden for an unassigned customer order."""
        res = self.client.get('/api/orders/ORD-P72-02/details', headers=self.sales_headers)
        self.assertEqual(res.status_code, 403)
        self.assertIn("Forbidden", res.get_json().get("error", ""))

    def test_17_order_details_salesperson_cannot_access_order_by_another_salesperson_for_unassigned_customer(self):
        """Salesperson cannot retrieve order details for an unassigned customer even if created by another salesperson."""
        # Salesperson 1 attempts to access ORD-P72-03 created by Salesperson 2 for unassigned CUS-P72-02
        res = self.client.get('/api/orders/ORD-P72-03/details', headers=self.sales_headers)
        self.assertEqual(res.status_code, 403)
        self.assertIn("Forbidden", res.get_json().get("error", ""))

        # Authoring Salesperson 2 can view their own order details
        res2 = self.client.get('/api/orders/ORD-P72-03/details', headers=self.sales2_headers)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()['order']['id'], 'ORD-P72-03')


if __name__ == '__main__':
    unittest.main()
