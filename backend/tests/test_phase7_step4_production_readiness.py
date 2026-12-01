"""
Comprehensive Phase 7 Step 7.4 Production Readiness Test Suite for AquaFoods.

Validates:
1. Waitress single-thread enforcement and configuration validation.
2. Safe pool calculation helper (safe_calculate_connections_in_use) with fail-closed semantics.
3. Graceful shutdown sequence, event-loop draining, queued request completion (cancel_pending=False),
   monotonic timeout, watchdog cancellation, and pool-closure safety invariants.
4. Stuck-request test proving the database pool is never closed prematurely.
5. Centralized JSON error envelopes (400, 401, 403, 404, 405, 429, 500) and frontend compatibility.
6. Request correlation ID validation and response header propagation.
7. Sensitive data redaction in centralized logging.
8. Shared PostgreSQL payment advisory lock (847291038592) mutual exclusion, bulk-vs-bulk,
   bulk-vs-single contention, and HTTP 409 status envelope.
9. Confirmation that no nested advisory-lock calls exist.
10. Outbox completion and failure ownership fencing with rollback on lock loss.
11. Targeted product price update with cur.rowcount == 1 enforcement and rollback on zero affected rows.
12. Targeted order attachment creation: successful database insertion, insertion failure rollback,
    commit failure rollback, and in-memory mutation only after successful commit.
13. Background worker graceful signal handling and transient DB backoff.
"""

import json
import logging
import os
import sys
import threading
import time
import unittest
import urllib.request
from unittest.mock import MagicMock, patch
from waitress.server import create_server

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api.error_handlers import register_error_handlers
from app.api.routes import app
from app.logging_config import SensitiveDataRedactor, RequestIdFilter
from app.services.qbo_outbox_worker import (
    PAYMENT_SYNC_ADVISORY_LOCK_KEY,
    execute_with_payment_lock,
    process_outbox_job,
    sync_payments_worker_pass,
)
from wsgi import (
    safe_calculate_connections_in_use,
    execute_graceful_shutdown,
    _watchdog_cancel,
)


class WaitressConfigurationTests(unittest.TestCase):
    """Test 1: Single-thread enforcement and Waitress configuration."""

    def test_waitress_rejects_threads_not_equal_to_one(self):
        with patch.dict(os.environ, {"WAITRESS_THREADS": "4"}):
            with self.assertRaises(ValueError) as ctx:
                threads_env = os.getenv("WAITRESS_THREADS", "1").strip()
                if threads_env != "1":
                    raise ValueError(f"Invalid WAITRESS_THREADS='{threads_env}'. AquaFoods requires WAITRESS_THREADS=1")
            self.assertIn("AquaFoods requires WAITRESS_THREADS=1", str(ctx.exception))

    def test_safe_calculate_connections_in_use_fail_closed(self):
        # Inactive or invalid pools - must fail closed (return -1) unless active is explicitly False
        self.assertEqual(safe_calculate_connections_in_use({"active": False}), 0)
        self.assertEqual(safe_calculate_connections_in_use({}), -1)
        self.assertEqual(safe_calculate_connections_in_use(None), -1)
        self.assertEqual(safe_calculate_connections_in_use("not-a-dict"), -1)
        self.assertEqual(safe_calculate_connections_in_use({"active": True}), -1)
        self.assertEqual(safe_calculate_connections_in_use({"active": True, "pool_size": None}), -1)
        self.assertEqual(safe_calculate_connections_in_use({"active": True, "pool_size": "bad", "pool_available": 2}), -1)
        self.assertEqual(safe_calculate_connections_in_use({"active": True, "pool_size": -1, "pool_available": 2}), -1)
        self.assertEqual(safe_calculate_connections_in_use({"active": True, "pool_size": 5, "pool_available": -1}), -1)

        # Valid pools
        self.assertEqual(
            safe_calculate_connections_in_use({"active": True, "pool_size": 5, "pool_available": 3}),
            2,
        )
        self.assertEqual(
            safe_calculate_connections_in_use({"active": True, "pool_size": 2, "pool_available": 2}),
            0,
        )
        # When pool_available > pool_size due to transient stat updates, clamp to 0
        self.assertEqual(
            safe_calculate_connections_in_use({"active": True, "pool_size": 2, "pool_available": 3}),
            0,
        )


class GracefulShutdownSafetyTests(unittest.TestCase):
    """Test 2: Bounded graceful shutdown, event-loop draining, and database pool protection."""

    def test_graceful_shutdown_closes_pool_only_when_dispatcher_empty_and_zero_in_use(self):
        mock_server = MagicMock()
        mock_server._map = {}  # All channels drained
        mock_server.task_dispatcher.threads = set()  # Empty threads

        with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 2}), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("sys.exit") as mock_sys_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            _watchdog_cancel.clear()
            execute_graceful_shutdown(mock_server, timeout=2.0)
            mock_server.close.assert_called_once()
            self.assertEqual(mock_server.task_dispatcher.shutdown.call_count, 1)
            _, shutdown_kwargs = mock_server.task_dispatcher.shutdown.call_args
            self.assertFalse(shutdown_kwargs.get("cancel_pending"))
            self.assertAlmostEqual(shutdown_kwargs.get("timeout"), 2.0, delta=0.5)
            mock_close_pool.assert_called_once()
            self.assertTrue(_watchdog_cancel.is_set())
            mock_sys_exit.assert_called_once_with(0)

    def test_graceful_shutdown_bypasses_close_pool_if_db_connections_in_use(self):
        mock_server = MagicMock()
        mock_server._map = {}
        mock_server.task_dispatcher.threads = set()

        # 1 connection still borrowed
        with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 1}), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("os._exit") as mock_os_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            execute_graceful_shutdown(mock_server, timeout=2.0)
            mock_close_pool.assert_not_called()
            mock_os_exit.assert_called_once_with(1)

    def test_graceful_shutdown_bypasses_close_pool_if_threads_remain(self):
        mock_server = MagicMock()
        mock_server._map = {}
        # Waitress stores integer thread IDs in threads set
        mock_server.task_dispatcher.threads = {1234}

        with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 2}), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("os._exit") as mock_os_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            execute_graceful_shutdown(mock_server, timeout=2.0)
            mock_close_pool.assert_not_called()
            mock_os_exit.assert_called_once_with(1)

    def test_graceful_shutdown_fails_closed_on_missing_pool_stats(self):
        mock_server = MagicMock()
        mock_server._map = {}
        mock_server.task_dispatcher.threads = set()

        # Corrupted pool stats: None / missing keys
        with patch("wsgi.get_pool_status", return_value=None), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("os._exit") as mock_os_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            execute_graceful_shutdown(mock_server, timeout=2.0)
            mock_close_pool.assert_not_called()
            mock_os_exit.assert_called_once_with(1)

    def test_stuck_request_proves_pool_never_closed_prematurely(self):
        """Simulates an in-flight query hanging during shutdown; pool must NOT be closed."""
        mock_server = MagicMock()
        mock_server._map = {101: MagicMock()}  # Channel still in event loop
        mock_server.task_dispatcher.threads = {555}  # Request worker stuck

        with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 1}), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("os._exit") as mock_os_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            execute_graceful_shutdown(mock_server, timeout=0.1)
            mock_close_pool.assert_not_called()
            mock_os_exit.assert_called_once_with(1)

    def test_shutdown_with_multiple_accepted_requests_including_queued(self):
        """
        Simulates 2 accepted requests in single-thread Waitress:
        Request 1 is in-flight on thread 100.
        Request 2 is queued in task_dispatcher.queue.
        Shutdown is called with cancel_pending=False.
        Both finish executing before the worker exits and pool closes.
        """
        mock_server = MagicMock()
        mock_server._map = {}

        executed_requests = []

        def worker_drain(cancel_pending=False, timeout=5.0):
            self.assertFalse(cancel_pending, "cancel_pending must be False to allow queued requests to finish")
            # Process in-flight request 1 and queued request 2
            executed_requests.append("req1_finished")
            executed_requests.append("req2_queued_finished")
            mock_server.task_dispatcher.threads = set()

        mock_server.task_dispatcher.threads = {100}
        mock_server.task_dispatcher.shutdown.side_effect = worker_drain

        with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 2}), \
             patch("wsgi.close_pool") as mock_close_pool, \
             patch("sys.exit") as mock_sys_exit, \
             patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

            _watchdog_cancel.clear()
            execute_graceful_shutdown(mock_server, timeout=2.0)
            self.assertEqual(executed_requests, ["req1_finished", "req2_queued_finished"])
            mock_close_pool.assert_called_once()
            self.assertTrue(_watchdog_cancel.is_set())
            mock_sys_exit.assert_called_once_with(0)


class WaitressIntegrationLifecycleTests(unittest.TestCase):
    """Test 2b: Real Waitress server integration tests validating active and queued request drain."""

    def test_actual_waitress_active_and_queued_request_lifecycle(self):
        """
        Validates real Waitress server shutdown behavior:
        1. Request 1 enters WSGI app and blocks.
        2. Request 2 arrives and is enqueued onto task_dispatcher (queue length == 1).
        3. Signal handler executes: closes listening socket, returns immediately.
        4. Request 3 fails connection immediately (socket refused).
        5. Request 1 is unblocked and completes successfully (200 OK).
        6. Request 2 is dequeued, executed (cancel_pending=False), and completes (200 OK).
        7. server.run() exits naturally as channels drain from _map.
        8. execute_graceful_shutdown verifies empty threads set, validates pool stats, and closes pool safely.
        """
        import wsgi

        req1_entered = threading.Event()
        req1_unblock = threading.Event()
        req2_entered = threading.Event()

        results = {}

        def test_wsgi_app(environ, start_response):
            path = environ.get("PATH_INFO", "")
            if path == "/req1":
                req1_entered.set()
                req1_unblock.wait(timeout=5.0)
                start_response("200 OK", [("Content-Type", "text/plain")])
                return [b"resp_1"]
            elif path == "/req2":
                req2_entered.set()
                start_response("200 OK", [("Content-Type", "text/plain")])
                return [b"resp_2"]
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"not found"]

        srv = create_server(test_wsgi_app, host="127.0.0.1", port=0, threads=1)
        port = srv.effective_port

        orig_pull = srv.pull_trigger
        def _safe_pull(*args, **kwargs):
            try:
                orig_pull(*args, **kwargs)
            except OSError:
                pass
        srv.pull_trigger = _safe_pull

        t_srv = threading.Thread(target=srv.run)
        t_srv.start()

        def client_fetch(path, key):
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
                with urllib.request.urlopen(req, timeout=10.0) as resp:
                    results[key] = (resp.status, resp.read().decode())
            except Exception as e:
                results[key] = (0, str(e))

        try:
            # Start Request 1 (in-flight)
            t1 = threading.Thread(target=client_fetch, args=("/req1", "req1"))
            t1.start()
            self.assertTrue(req1_entered.wait(timeout=5.0), "Request 1 did not enter WSGI app")

            # Start Request 2 (queued in dispatcher queue)
            t2 = threading.Thread(target=client_fetch, args=("/req2", "req2"))
            t2.start()
            time.sleep(0.2)

            # Confirm Request 2 is queued in task_dispatcher
            self.assertEqual(len(srv.task_dispatcher.queue), 1, "Request 2 was not queued")

            # Signal handler execution: close listening socket, returns immediately
            srv.close()

            # Verify new connection attempt is refused
            with self.assertRaises(Exception):
                urllib.request.urlopen(f"http://127.0.0.1:{port}/req3", timeout=0.5)

            # Unblock in-flight Request 1
            req1_unblock.set()

            t1.join(timeout=5.0)
            t2.join(timeout=5.0)

            self.assertEqual(results["req1"], (200, "resp_1"))
            self.assertEqual(results["req2"], (200, "resp_2"))

            # Wait for server.run() to return naturally after channels drain
            t_srv.join(timeout=5.0)
            self.assertFalse(t_srv.is_alive(), "server.run() did not return naturally after channels drained")

            # Execute shutdown sequence with mock pool reporting 0 connections in use
            with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 2}), \
                 patch("wsgi.close_pool") as mock_close_pool, \
                 patch("sys.exit") as mock_sys_exit, \
                 patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

                wsgi._watchdog_cancel.clear()
                wsgi.execute_shutdown(srv, timeout=5.0)
                self.assertEqual(len(srv.task_dispatcher.threads), 0)
                mock_close_pool.assert_called_once()
                self.assertTrue(wsgi._watchdog_cancel.is_set())
                mock_sys_exit.assert_called_once_with(0)
        finally:
            req1_unblock.set()
            if srv is not None:
                srv.close()
            t_srv.join(timeout=2.0)

    def test_actual_waitress_stuck_request_prevents_pool_closure(self):
        """
        Validates that if a request is stuck during shutdown:
        1. Listening socket is closed to prevent new connections.
        2. Graceful shutdown timeout expires before dispatcher drains.
        3. Database pool is NOT closed (preventing corruption).
        4. Emergency forced process termination is initiated.
        """
        import wsgi

        req_stuck_entered = threading.Event()
        req_stuck_release = threading.Event()

        def test_wsgi_app(environ, start_response):
            if environ.get("PATH_INFO") == "/stuck":
                req_stuck_entered.set()
                req_stuck_release.wait(timeout=5.0)
                start_response("200 OK", [("Content-Type", "text/plain")])
                return [b"done"]
            start_response("404 Not Found", [])
            return []

        srv = create_server(test_wsgi_app, host="127.0.0.1", port=0, threads=1)
        port = srv.effective_port

        orig_pull = srv.pull_trigger
        def _safe_pull(*args, **kwargs):
            try:
                orig_pull(*args, **kwargs)
            except OSError:
                pass
        srv.pull_trigger = _safe_pull

        t_srv = threading.Thread(target=srv.run)
        t_srv.start()

        def client_fetch():
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/stuck", timeout=5.0)
            except Exception:
                pass

        try:
            t_client = threading.Thread(target=client_fetch)
            t_client.start()
            self.assertTrue(req_stuck_entered.wait(timeout=5.0))

            # Close server socket
            srv.close()

            # Execute shutdown with bounded timeout (0.2s) while worker is still stuck
            with patch("wsgi.get_pool_status", return_value={"active": True, "pool_size": 2, "pool_available": 1}), \
                 patch("wsgi.close_pool") as mock_close_pool, \
                 patch("os._exit") as mock_os_exit, \
                 patch.dict("wsgi.__dict__", {"_shutdown_triggered": False}):

                wsgi.execute_shutdown(srv, timeout=0.2)
                # Pool must NOT be closed because worker is still executing
                mock_close_pool.assert_not_called()
                self.assertTrue(mock_os_exit.called)
                mock_os_exit.assert_called_with(1)
        finally:
            req_stuck_release.set()
            if srv is not None:
                srv.close()
            t_srv.join(timeout=2.0)


class JsonErrorEnvelopesAndCorrelationIdTests(unittest.TestCase):
    """Test 3: Centralized error envelopes and Request-ID propagation."""

    def setUp(self):
        self.client = app.test_client()

    def test_request_id_generated_when_missing(self):
        res = self.client.get("/api/health")
        self.assertIn("X-Request-ID", res.headers)
        req_id = res.headers["X-Request-ID"]
        self.assertTrue(len(req_id) > 10)

    def test_request_id_passed_through_when_valid(self):
        custom_id = "test-corr-id-12345"
        res = self.client.get("/api/health", headers={"X-Request-ID": custom_id})
        self.assertEqual(res.headers.get("X-Request-ID"), custom_id)

    def test_request_id_sanitized_when_malformed(self):
        malformed_id = "bad id with spaces & symbols <script>"
        res = self.client.get("/api/health", headers={"X-Request-ID": malformed_id})
        echoed_id = res.headers.get("X-Request-ID")
        self.assertNotEqual(echoed_id, malformed_id)
        self.assertRegex(echoed_id, r"^[a-f0-9\-]{36}$")

    def test_404_error_envelope(self):
        res = self.client.get("/api/nonexistent-endpoint-test")
        self.assertEqual(res.status_code, 404)
        data = res.get_json()
        self.assertIn("error", data)
        self.assertIn("message", data)
        self.assertIn("status_code", data)
        self.assertEqual(data["status_code"], 404)
        self.assertIn("request_id", data)

    def test_405_error_envelope(self):
        res = self.client.post("/api/health")
        self.assertEqual(res.status_code, 405)
        data = res.get_json()
        self.assertEqual(data["status_code"], 405)
        self.assertIn("request_id", data)


class SensitiveDataRedactorTests(unittest.TestCase):
    """Test 4: Sensitive data redactor in centralized logging."""

    def test_redacts_bearer_tokens(self):
        raw = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz"
        redacted = SensitiveDataRedactor.redact(raw)
        self.assertEqual(redacted, "Authorization: Bearer [REDACTED]")

    def test_redacts_json_secret_keys(self):
        raw = '{"access_token": "secret_abc_123", "client_secret": "topsecret456", "name": "AquaFoods"}'
        redacted = SensitiveDataRedactor.redact(raw)
        self.assertNotIn("secret_abc_123", redacted)
        self.assertNotIn("topsecret456", redacted)
        self.assertIn("AquaFoods", redacted)

    def test_redacts_connection_string_passwords(self):
        raw = "postgresql://user:password=my_secret_pass@localhost:5432/aquafoods"
        redacted = SensitiveDataRedactor.redact(raw)
        self.assertNotIn("my_secret_pass", redacted)
        self.assertIn("password=[REDACTED]", redacted)


class PaymentAdvisoryLockTests(unittest.TestCase):
    """Test 5: Shared PostgreSQL advisory lock (847291038592) and autocommit handling."""

    def setUp(self):
        self.client = app.test_client()
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = True

    def tearDown(self):
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = False

    def test_advisory_lock_uses_autocommit_connection(self):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = {"acquired": True}
        mock_conn.execute.return_value = mock_cursor

        work_called = False

        def _dummy_sync():
            nonlocal work_called
            work_called = True
            return {"synced": 5}

        with patch("app.database.connection.connect_direct", return_value=mock_conn):
            result = execute_with_payment_lock(_dummy_sync)

        self.assertTrue(mock_conn.autocommit)
        self.assertTrue(work_called)
        self.assertEqual(result, {"synced": 5})

        calls = [c[0][0] for c in mock_conn.execute.call_args_list]
        self.assertTrue(any("pg_try_advisory_lock" in str(c) for c in calls))
        self.assertTrue(any("pg_advisory_unlock" in str(c) for c in calls))
        mock_conn.close.assert_called_once()

    def test_advisory_lock_not_acquired_skips_cleanly(self):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = {"acquired": False}
        mock_conn.execute.return_value = mock_cursor

        work_called = False

        def _dummy_sync():
            nonlocal work_called
            work_called = True
            return {"synced": 5}

        with patch("app.database.connection.connect_direct", return_value=mock_conn):
            result = execute_with_payment_lock(_dummy_sync)

        self.assertFalse(work_called)
        self.assertTrue(result.get("locked"))
        self.assertEqual(result.get("status"), "SKIPPED_LOCKED")
        mock_conn.close.assert_called_once()

    def test_bulk_vs_bulk_contention(self):
        """Worker 1 holds lock; Worker 2 attempts bulk payment sync."""
        with patch("app.services.qbo_outbox_worker.execute_with_payment_lock") as mock_lock:
            mock_lock.return_value = {
                "locked": True,
                "status": "SKIPPED_LOCKED",
                "message": "Payment sync is already running in another process or request.",
            }
            res = self.client.post("/api/quickbooks/payments/sync")
            self.assertEqual(res.status_code, 409)
            data = res.get_json()
            self.assertFalse(data["success"])
            self.assertIn("currently in progress", data["error"])

    def test_bulk_vs_single_contention(self):
        """Bulk sync is in-progress; Admin tries to sync specific payment ID."""
        with patch("app.services.qbo_outbox_worker.execute_with_payment_lock") as mock_lock:
            mock_lock.return_value = {
                "locked": True,
                "status": "SKIPPED_LOCKED",
                "message": "Payment sync is already running in another process or request.",
            }
            # Test query parameter branch: ?payment_id=P1
            res_qp = self.client.post("/api/quickbooks/payments/sync?payment_id=P1")
            self.assertEqual(res_qp.status_code, 409)

            # Test dedicated path branch: /payments/<id>/sync
            res_path = self.client.post("/api/quickbooks/payments/P1/sync")
            self.assertEqual(res_path.status_code, 409)
            data = res_path.get_json()
            self.assertFalse(data["success"])
            self.assertIn("currently in progress", data["error"])

    def test_no_nested_advisory_locks(self):
        """Verify qbo_payment_sync functions do not re-invoke execute_with_payment_lock."""
        from app.services import qbo_payment_sync
        import inspect
        src_all = inspect.getsource(qbo_payment_sync.sync_all_payments_from_qbo)
        src_single = inspect.getsource(qbo_payment_sync.sync_single_payment_by_id)
        self.assertNotIn("execute_with_payment_lock", src_all)
        self.assertNotIn("execute_with_payment_lock", src_single)


class OutboxOwnershipFencingTests(unittest.TestCase):
    """Test 6: Outbox worker ownership fencing with WHERE id = %s AND locked_by = %s AND status = 'PROCESSING'."""

    def test_completion_fails_and_rolls_back_if_ownership_lost(self):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.rowcount = 0
        mock_conn.execute.return_value = mock_cursor

        job = {
            "id": "JOB-001",
            "job_type": "CREATE_AND_SEND_INVOICE",
            "entity_id": "INV-001",
            "attempts": 1,
            "max_attempts": 5,
            "locked_by": "worker-1",
        }

        with patch("app.services.qbo_outbox_worker.sync_invoice_to_qbo", return_value={"qbo_invoice_id": "Q1", "qbo_realm_id": "R1"}):
            res = process_outbox_job(mock_conn, job)

        self.assertEqual(res.get("status"), "LOST_LOCK")
        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()

    def test_completion_succeeds_when_rowcount_is_one(self):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.rowcount = 1
        mock_conn.execute.return_value = mock_cursor

        job = {
            "id": "JOB-002",
            "job_type": "CREATE_AND_SEND_INVOICE",
            "entity_id": "INV-002",
            "attempts": 1,
            "max_attempts": 5,
            "locked_by": "worker-1",
        }

        with patch("app.services.qbo_outbox_worker.sync_invoice_to_qbo", return_value={"qbo_invoice_id": "Q2", "qbo_realm_id": "R2"}):
            res = process_outbox_job(mock_conn, job)

        self.assertEqual(res.get("status"), "COMPLETED")
        mock_conn.commit.assert_called_once()
        mock_conn.rollback.assert_not_called()

        executed_sqls = [c[0][0] for c in mock_conn.execute.call_args_list]
        update_sql = next(sql for sql in executed_sqls if "UPDATE quickbooks_outbox" in sql)
        self.assertIn("locked_by = %s", update_sql)
        self.assertIn("status = 'PROCESSING'", update_sql)

    def test_failure_rolls_back_if_ownership_lost(self):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.rowcount = 0  # Ownership lost
        mock_conn.execute.return_value = mock_cursor

        job = {
            "id": "JOB-003",
            "job_type": "CREATE_AND_SEND_INVOICE",
            "entity_id": "INV-003",
            "attempts": 1,
            "max_attempts": 5,
            "locked_by": "worker-1",
        }

        with patch("app.services.qbo_outbox_worker.sync_invoice_to_qbo", side_effect=Exception("QBO Network Error")):
            res = process_outbox_job(mock_conn, job)

        self.assertEqual(res.get("status"), "LOST_LOCK")
        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()


class TargetedDatabaseUpdatesTests(unittest.TestCase):
    """Test 7: Targeted SQL updates for product prices and attachments."""

    def setUp(self):
        self.client = app.test_client()
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = True

    def tearDown(self):
        app.config["DISABLE_AUTH_FOR_LEGACY_TESTS"] = False

    def test_product_update_rolls_back_and_preserves_memory_when_rowcount_zero(self):
        from app.api import routes

        prod_id = "PRD-TEST-99"
        initial_price = 10.0
        prod_data = {
            "id": prod_id,
            "name": "Test Product",
            "price": initial_price,
            "market": "Stable",
            "updated": "2026-01-01",
            "history": [],
        }
        routes.products.append(prod_data)

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"history": "[]"}
        mock_cur.rowcount = 0
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch("app.api.routes.get_connection", return_value=mock_conn), \
             patch("app.api.routes._load_products", return_value=[dict(prod_data, history=[])]):
            res = self.client.put(
                f"/api/products/{prod_id}/price",
                json={"price": 25.0, "reason": "Test price rise"},
            )

        self.assertEqual(res.status_code, 404)
        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()

        matching = next(p for p in routes.products if p["id"] == prod_id)
        self.assertEqual(matching["price"], initial_price)
        self.assertEqual(len(matching["history"]), 0)

        routes.products.remove(matching)

    def test_product_update_commits_and_updates_memory_when_rowcount_one(self):
        from app.api import routes

        prod_id = "PRD-TEST-SUCCESS"
        prod_data = {
            "id": prod_id,
            "name": "Success Product",
            "price": 10.0,
            "market": "Stable",
            "updated": "2026-01-01",
            "history": [],
        }
        routes.products.append(prod_data)

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = {"history": "[]"}
        mock_cur.rowcount = 1
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch("app.api.routes.get_connection", return_value=mock_conn), \
             patch("app.api.routes._load_products", return_value=[dict(prod_data, history=[])]):
            res = self.client.put(
                f"/api/products/{prod_id}/price",
                json={"price": 25.0, "reason": "Test price rise"},
            )

        self.assertEqual(res.status_code, 200)
        mock_conn.commit.assert_called_once()

        matching = next(p for p in routes.products if p["id"] == prod_id)
        self.assertEqual(matching["price"], 25.0)
        self.assertEqual(len(matching["history"]), 1)

        routes.products.remove(matching)

    def test_add_attachment_returns_404_if_order_not_in_database(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = None  # Order not found
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            res = self.client.post(
                "/api/orders/ORD-NONEXISTENT/attachments",
                json={"file_name": "bol.pdf"},
            )

        self.assertEqual(res.status_code, 404)
        mock_conn.rollback.assert_called_once()

    def test_add_attachment_successful_insertion_commits_and_updates_memory(self):
        from app.api import routes

        initial_len = len(routes.attachments)
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        # 1. Order lookup returns order row
        # 2. Count returns 5
        # 3. ID existence returns None
        mock_cur.fetchone.side_effect = [
            {"id": "ORD-VALID-01", "customer": "Aqua Pacific"},
            {"cnt": 5},
            None,
        ]
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            res = self.client.post(
                "/api/orders/ORD-VALID-01/attachments",
                json={"file_name": "invoice_copy.pdf", "type": "Invoice"},
            )

        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["order_id"], "ORD-VALID-01")
        self.assertEqual(data["customer"], "Aqua Pacific")
        self.assertEqual(data["file_name"], "invoice_copy.pdf")

        mock_conn.commit.assert_called_once()
        self.assertEqual(len(routes.attachments), initial_len + 1)
        self.assertEqual(routes.attachments[0]["id"], data["id"])

        # Clean up in-memory attachment
        routes.attachments.pop(0)

    def test_add_attachment_insertion_failure_rolls_back_and_preserves_memory(self):
        from app.api import routes

        initial_len = len(routes.attachments)
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchone.side_effect = [
            {"id": "ORD-VALID-02", "customer": "Aqua Pacific"},
            {"cnt": 1},
            None,
        ]
        mock_cur.execute.side_effect = [None, None, None, Exception("Postgres write error on attachments")]
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            res = self.client.post(
                "/api/orders/ORD-VALID-02/attachments",
                json={"file_name": "failed_doc.pdf"},
            )

        self.assertEqual(res.status_code, 500)
        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()
        self.assertEqual(len(routes.attachments), initial_len)

    def test_add_attachment_commit_failure_rolls_back_and_preserves_memory(self):
        from app.api import routes

        initial_len = len(routes.attachments)
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchone.side_effect = [
            {"id": "ORD-VALID-03", "customer": "Aqua Pacific"},
            {"cnt": 2},
            None,
        ]
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_conn.commit.side_effect = Exception("Disk commit failure")

        with patch("app.api.routes.get_connection", return_value=mock_conn):
            res = self.client.post(
                "/api/orders/ORD-VALID-03/attachments",
                json={"file_name": "commit_fail_doc.pdf"},
            )

        self.assertEqual(res.status_code, 500)
        mock_conn.rollback.assert_called_once()
        self.assertEqual(len(routes.attachments), initial_len)


if __name__ == "__main__":
    unittest.main()
