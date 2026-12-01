"""
Production WSGI Entrypoint for AquaFoods using Waitress.
Enforces single-thread execution to protect shared in-memory runtime data,
provides request correlation, and implements a bounded, two-phase graceful shutdown.
"""

import logging
import os
import signal
import sys
import threading
import time
from dotenv import load_dotenv

# Load environment configuration
BACKEND_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BACKEND_DIR, ".env"))

# 1. Enforce strict single-thread execution
threads_env = os.getenv("WAITRESS_THREADS", "1").strip()
if threads_env != "1":
    raise ValueError(
        f"Invalid WAITRESS_THREADS='{threads_env}'. AquaFoods requires WAITRESS_THREADS=1 "
        "to ensure in-memory runtime data consistency."
    )

from app.logging_config import setup_logging

setup_logging(app_name="web")
logger = logging.getLogger("aquafoods.wsgi")

from app.main import app
from app.database.connection import close_pool, get_pool_status

server = None
OVERALL_SHUTDOWN_TIMEOUT = float(os.getenv("WAITRESS_SHUTDOWN_TIMEOUT", "15.0"))
_shutdown_lock = threading.Lock()
_shutdown_triggered = False
_watchdog_cancel = threading.Event()


def safe_calculate_connections_in_use(pool_status: dict) -> int:
    """
    Safely compute borrowed PostgreSQL pool connections.
    Missing, None, or inactive stats are never assumed to be zero.
    Returns -1 if status cannot be determined reliably (fail-closed).
    """
    if not isinstance(pool_status, dict):
        return -1

    if pool_status.get("active") is False:
        return 0

    if not pool_status.get("active"):
        return -1

    pool_size = pool_status.get("pool_size")
    pool_available = pool_status.get("pool_available")

    if pool_size is None or pool_available is None:
        return -1

    try:
        size = int(pool_size)
        available = int(pool_available)
        if size < 0 or available < 0:
            return -1
        return max(0, size - available)
    except (ValueError, TypeError):
        return -1


def _emergency_watchdog(deadline: float, timeout_seconds: float, cancel_event: threading.Event):
    """
    Emergency watchdog thread enforcing a strict monotonic overall shutdown deadline.
    If the event loop or dispatcher does not exit before the deadline,
    initiates an immediate forced process termination without closing the pool.
    """
    while time.monotonic() < deadline:
        if cancel_event.wait(0.1):
            return  # Cleanly cancelled on successful shutdown

    logger.critical(
        "Overall shutdown deadline (%.1fs) expired! Event loop or worker thread failed to drain. "
        "Aborting close_pool() to protect in-flight transactions; executing forced process termination.",
        timeout_seconds,
    )
    os._exit(1)


def _start_watchdog_if_needed(timeout_seconds: float) -> float:
    deadline = time.monotonic() + timeout_seconds
    watchdog = threading.Thread(
        target=_emergency_watchdog,
        args=(deadline, timeout_seconds, _watchdog_cancel),
        daemon=True,
    )
    watchdog.start()
    return deadline


def execute_shutdown(target_server, timeout: float = None):
    """
    Executes post-run graceful shutdown on the Main Thread after server.run() has returned:
    1. Arms emergency watchdog if not already armed.
    2. Ensures listening socket is closed.
    3. Shuts down task dispatcher with cancel_pending=False so queued requests complete.
    4. Verifies worker thread set is empty.
    5. Validates database pool statistics and confirms 0 connections in use.
    6. Calls close_pool() only when all conditions are satisfied.
    7. Disarms watchdog on clean exit.
    """
    global _shutdown_triggered
    with _shutdown_lock:
        if _shutdown_triggered:
            return
        _shutdown_triggered = True

    resolved_timeout = timeout or OVERALL_SHUTDOWN_TIMEOUT
    deadline = _start_watchdog_if_needed(resolved_timeout)

    logger.info("Event loop exited. Initiating task dispatcher shutdown (timeout: %.1fs)...", resolved_timeout)

    # Ensure listening socket is closed
    if target_server is not None:
        try:
            target_server.close()
        except Exception as err:
            logger.warning("Error ensuring listening socket closed: %s", err)

    # If called standalone where server.run() was not running, drain channels if needed
    channels_drained = True
    if target_server is not None and hasattr(target_server, "_map"):
        while time.monotonic() < deadline:
            if len(target_server._map) == 0:
                break
            time.sleep(0.05)
        else:
            channels_drained = False
            logger.warning("Event loop connection drain timed out; active channels remain in _map.")

    # Shut down task dispatcher with cancel_pending=False to process queued tasks
    dispatcher_empty = False
    if target_server is not None and hasattr(target_server, "task_dispatcher"):
        remaining = max(0.5, deadline - time.monotonic())
        try:
            target_server.task_dispatcher.shutdown(
                cancel_pending=False,
                timeout=min(5.0, remaining),
            )
        except Exception as err:
            logger.warning("Error during task dispatcher shutdown: %s", err)

        threads_set = getattr(target_server.task_dispatcher, "threads", None)
        dispatcher_empty = isinstance(threads_set, set) and len(threads_set) == 0

    # Validate database pool statistics safely (fail-closed)
    status = get_pool_status()
    in_use = safe_calculate_connections_in_use(status)

    # Decision: Graceful pool closure vs. Forced process termination
    if channels_drained and dispatcher_empty and in_use == 0:
        logger.info("All worker threads terminated, event loop drained, and zero database connections in use.")
        logger.info("Closing PostgreSQL connection pool...")
        try:
            close_pool()
        except Exception as err:
            logger.warning("Error closing database connection pool: %s", err)
        _watchdog_cancel.set()
        logger.info("Graceful shutdown completed successfully.")
        sys.exit(0)
    else:
        remaining_threads = (
            len(target_server.task_dispatcher.threads)
            if hasattr(target_server, "task_dispatcher") and hasattr(target_server.task_dispatcher, "threads")
            else -1
        )
        logger.critical(
            "Graceful drain incomplete! Remaining worker threads: %d, DB connections in use: %d, channels drained: %s. "
            "Aborting close_pool() to prevent data corruption. Initiating forced process termination.",
            remaining_threads,
            in_use,
            channels_drained,
        )
        os._exit(1)


# Backward-compatibility alias
execute_graceful_shutdown = execute_shutdown


def _sig_handler(signum, frame):
    """
    Asynchronous OS Signal Handler (executes on Main Thread).
    Non-blocking: Closes listening socket, arms watchdog, and returns control
    immediately to the main execution flow so server.run() can drain accepted requests.
    """
    sig_name = getattr(signal.Signals(signum), "name", str(signum)) if hasattr(signal, "Signals") else str(signum)
    logger.info("Received %s signal. Stopping listener and returning to event loop to drain...", sig_name)
    _start_watchdog_if_needed(OVERALL_SHUTDOWN_TIMEOUT)
    if server is not None:
        try:
            server.close()
        except Exception as err:
            logger.warning("Error closing listening socket in signal handler: %s", err)


def create_production_server(host: str = None, port: int = None):
    from waitress.server import create_server
    h = host or os.getenv("HOST", "127.0.0.1")
    p = int(port or os.getenv("PORT", "5000"))
    srv = create_server(app, host=h, port=p, threads=1)

    # Ensure pulling the trigger after server.close() is safely handled without socket error
    orig_pull = srv.pull_trigger
    def _safe_pull_trigger(*args, **kwargs):
        try:
            orig_pull(*args, **kwargs)
        except OSError:
            pass
    srv.pull_trigger = _safe_pull_trigger
    return srv


def main():
    global server
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))

    server = create_production_server(host=host, port=port)
    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    logger.info("Waitress serving on http://%s:%d (threads=1)", host, port)
    try:
        server.run()
    finally:
        # server.run() has returned naturally on the Main Thread after all accepted channels drained
        execute_shutdown(server, timeout=OVERALL_SHUTDOWN_TIMEOUT)


if __name__ == "__main__":
    main()
