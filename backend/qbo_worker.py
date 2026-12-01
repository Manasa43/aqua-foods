r"""
Standalone QuickBooks Outbox & Payment Synchronization Worker CLI (Windows / Linux).

Runs outside Flask / Gunicorn request workers so quickbooks_outbox jobs
and QuickBooks Payment polling/synchronization execute independently and safely.

Features:
- Bounded, graceful signal-driven termination (SIGINT / SIGTERM).
- Centralized structured logging with sensitive data redaction (logs/worker.log).
- Mutual exclusion via PostgreSQL advisory locks for payment synchronization.
- Exponential backoff recovery for transient database connection errors.

Usage:
  Single batch pass (processes outbox jobs and syncs QuickBooks payments once):
    .\backend\.venv\Scripts\python.exe backend/qbo_worker.py --once

  Single pass for payments only:
    .\backend\.venv\Scripts\python.exe backend/qbo_worker.py --once --payments-only

  Continuous polling loop (default every 10 seconds for outbox, 30 seconds for payments):
    .\backend\.venv\Scripts\python.exe backend/qbo_worker.py --poll-interval 10
"""

import argparse
import logging
import os
import signal
import sys
import threading
import time

from dotenv import load_dotenv

BACKEND_DIR = os.path.abspath(os.path.dirname(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

load_dotenv(os.path.join(BACKEND_DIR, ".env"))

from app.database.connection import connect, close_pool  # noqa: E402
from app.logging_config import setup_logging  # noqa: E402
from app.services.qbo_outbox_worker import run_worker_once, sync_payments_worker_pass  # noqa: E402

try:
    import psycopg
    DBOperationalError = psycopg.OperationalError
except (ImportError, AttributeError):
    DBOperationalError = OSError

# Initialize centralized logging for background worker
setup_logging(app_name="worker")
logger = logging.getLogger("aquafoods.qbo_worker")

# Graceful termination event
shutdown_event = threading.Event()


def _sig_handler(signum, frame):
    sig_name = getattr(signal.Signals(signum), "name", str(signum)) if hasattr(signal, "Signals") else str(signum)
    logger.info("Received shutdown signal %s, initiating graceful worker stop...", sig_name)
    shutdown_event.set()


def _connection_factory():
    return connect()


def main():
    parser = argparse.ArgumentParser(description="AquaFoods QuickBooks Outbox & Payment Worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process currently due jobs / payments once and exit.",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=10.0,
        help="Seconds to sleep between outbox polling passes (default: 10).",
    )
    parser.add_argument(
        "--payment-interval",
        type=float,
        default=30.0,
        help="Seconds between payment synchronization passes in continuous mode (default: 30).",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=25,
        help="Maximum outbox jobs to process per polling batch (default: 25).",
    )
    parser.add_argument(
        "--backoff-seconds",
        type=int,
        default=30,
        help="Base exponential backoff delay in seconds (default: 30).",
    )
    parser.add_argument(
        "--payments-only",
        action="store_true",
        help="Only run QuickBooks payment synchronization (skip invoice outbox jobs).",
    )
    parser.add_argument(
        "--full-payment-sync",
        action="store_true",
        help="Run full payment sync instead of incremental timestamp-based sync.",
    )
    args = parser.parse_args()

    # Register OS signal handlers for graceful shutdown
    try:
        signal.signal(signal.SIGINT, _sig_handler)
    except (ValueError, OSError):
        pass
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, _sig_handler)
        except (ValueError, OSError):
            pass

    # Verify database connectivity safely without running migrations or DDL
    try:
        with _connection_factory() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
    except Exception as exc:
        logger.error("Failed to connect to PostgreSQL: %s", exc)
        return

    logger.info("QuickBooks Worker initialized.")

    if args.once:
        try:
            if not args.payments_only:
                outbox_summary = run_worker_once(
                    _connection_factory,
                    max_jobs=args.max_jobs,
                    base_backoff_seconds=args.backoff_seconds,
                )
                logger.info("Invoice Outbox batch summary: %s", outbox_summary)

            pay_summary = sync_payments_worker_pass(
                _connection_factory,
                full_sync=args.full_payment_sync,
            )
            logger.info("Payment synchronization summary: %s", pay_summary)
        finally:
            close_pool()
        return

    logger.info(
        "Worker starting in continuous loop (outbox: %.1fs, payments: %.1fs). Press Ctrl+C to stop.",
        args.poll_interval,
        args.payment_interval,
    )

    last_payment_run = 0.0
    consecutive_db_errors = 0

    try:
        while not shutdown_event.is_set():
            now_ts = time.time()

            try:
                if not args.payments_only:
                    summary = run_worker_once(
                        _connection_factory,
                        max_jobs=args.max_jobs,
                        base_backoff_seconds=args.backoff_seconds,
                    )
                    if summary["processed"] > 0:
                        logger.info("Outbox processed batch: %s", summary)

                if now_ts - last_payment_run >= args.payment_interval:
                    pay_res = sync_payments_worker_pass(
                        _connection_factory,
                        full_sync=args.full_payment_sync,
                    )
                    if (
                        pay_res.get("synced", 0) > 0
                        or pay_res.get("updated", 0) > 0
                        or pay_res.get("voided", 0) > 0
                    ):
                        logger.info("Payment sync update: %s", pay_res)
                    last_payment_run = now_ts

                # Reset error counter on successful pass
                consecutive_db_errors = 0

            except DBOperationalError as db_err:
                consecutive_db_errors += 1
                backoff_delay = min(30.0, 5.0 * (2 ** (consecutive_db_errors - 1)))
                logger.warning(
                    "Database operational error encountered (attempt %d). Backing off for %.1fs: %s",
                    consecutive_db_errors,
                    backoff_delay,
                    db_err,
                )
                if shutdown_event.wait(backoff_delay):
                    break
                continue
            except Exception as loop_err:
                logger.error("Unexpected worker loop error: %s", loop_err, exc_info=True)

            # Wait for poll interval or early shutdown signal
            if shutdown_event.wait(max(1.0, args.poll_interval)):
                break

    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received.")
    finally:
        logger.info("QuickBooks Worker stopping cleanly...")
        close_pool()
        logger.info("QuickBooks Worker stopped cleanly.")


if __name__ == "__main__":
    main()
