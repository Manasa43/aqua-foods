"""
Durable QuickBooks Outbox Worker Service (Phase 4).

Processes quickbooks_outbox jobs cleanly outside Flask/Gunicorn request threads
using PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED, exponential backoff retries,
dead-letter FAILED states for Admin review, and sync state tracking.
"""

import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

from .qbo_invoice_sync import InvoiceSyncError, _sanitize_error, sync_invoice_to_qbo

logger = logging.getLogger("aquafoods.services.qbo_outbox_worker")

SUPPORTED_OUTBOX_JOB_TYPES = ("CREATE_AND_SEND_INVOICE",)
PAYMENT_SYNC_ADVISORY_LOCK_KEY = 847291038592


def execute_with_payment_lock(
    sync_fn: Callable[[], Any],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Execute a payment synchronization function while holding PostgreSQL advisory lock 847291038592.
    Uses a dedicated direct autocommit connection to avoid holding an open transaction
    during external QuickBooks network calls.
    If the lock is held by another process or thread, returns a conflict/lock status.
    """
    from ..database.connection import connect_direct

    lock_conn = connect_direct(config)
    lock_conn.autocommit = True
    acquired = False
    try:
        cur = lock_conn.execute(
            "SELECT pg_try_advisory_lock(%s) AS acquired",
            (PAYMENT_SYNC_ADVISORY_LOCK_KEY,),
        )
        row = cur.fetchone()
        acquired = bool(row and (row.get("acquired") or (isinstance(row, tuple) and row[0])))
        if not acquired:
            logger.info(
                "Payment synchronization skipped: advisory lock %s is currently held by another worker.",
                PAYMENT_SYNC_ADVISORY_LOCK_KEY,
            )
            return {
                "locked": True,
                "status": "SKIPPED_LOCKED",
                "message": "Payment sync is already running in another process or request.",
            }

        return sync_fn()
    finally:
        if acquired:
            try:
                lock_conn.execute(
                    "SELECT pg_advisory_unlock(%s)",
                    (PAYMENT_SYNC_ADVISORY_LOCK_KEY,),
                )
            except Exception as unlock_err:
                logger.warning(
                    "Failed to release payment advisory lock %s: %s",
                    PAYMENT_SYNC_ADVISORY_LOCK_KEY,
                    unlock_err,
                )
        try:
            lock_conn.close()
        except Exception:
            pass


def _default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:6]}"


def _record_sync_state(
    connection,
    realm_id: Optional[str],
    entity_type: str,
    last_status: str,
    last_error: Optional[str] = None,
    records_delta: int = 0,
) -> None:
    target_realm = (realm_id or "GLOBAL").strip() or "GLOBAL"
    now = datetime.now(timezone.utc)
    state_id = f"SYNC-{target_realm[:16]}-{entity_type}"
    connection.execute(
        """
        INSERT INTO quickbooks_sync_state (
            id, realm_id, entity_type, last_synced_at, last_status,
            last_error, records_processed, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (realm_id, entity_type)
        DO UPDATE SET
            last_synced_at = EXCLUDED.last_synced_at,
            last_status = EXCLUDED.last_status,
            last_error = EXCLUDED.last_error,
            records_processed = quickbooks_sync_state.records_processed + EXCLUDED.records_processed,
            updated_at = EXCLUDED.updated_at
        """,
        (
            state_id,
            target_realm,
            entity_type,
            now,
            last_status,
            last_error,
            max(0, int(records_delta)),
            now,
            now,
        ),
    )


def claim_next_outbox_job(
    connection,
    worker_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Atomically claim one due outbox job using FOR UPDATE SKIP LOCKED.
    Concurrent workers will skip rows locked by peers and never claim the same job.
    """
    locker = worker_id or _default_worker_id()
    row = connection.execute(
        """
        WITH next_job AS (
            SELECT id
            FROM quickbooks_outbox
            WHERE status IN ('PENDING', 'RETRY')
              AND next_attempt_at <= CURRENT_TIMESTAMP
              AND attempts < max_attempts
            ORDER BY next_attempt_at ASC, created_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        UPDATE quickbooks_outbox o
        SET status = 'PROCESSING',
            attempts = o.attempts + 1,
            locked_at = CURRENT_TIMESTAMP,
            locked_by = %s,
            updated_at = CURRENT_TIMESTAMP
        FROM next_job
        WHERE o.id = next_job.id
        RETURNING o.*
        """,
        (locker,),
    ).fetchone()
    connection.commit()
    return dict(row) if row else None


def compute_backoff_seconds(attempt_number: int, base_seconds: int = 30) -> int:
    exponent = max(0, int(attempt_number) - 1)
    delay = int(base_seconds) * (2 ** exponent)
    return min(3600, max(1, delay))


def process_outbox_job(
    connection,
    job: Dict[str, Any],
    base_backoff_seconds: int = 30,
) -> Dict[str, Any]:
    """
    Execute a single claimed outbox job and persist completion, retry backoff,
    or permanent FAILED state on max_attempts exhaustion.
    Guarantees worker ownership fencing on all completion and failure updates.
    """
    job_id = job["id"]
    job_type = job["job_type"]
    entity_id = job["entity_id"]
    attempts = int(job.get("attempts") or 1)
    max_attempts = int(job.get("max_attempts") or 5)
    worker_id = job.get("locked_by") or ""

    try:
        if job_type not in SUPPORTED_OUTBOX_JOB_TYPES:
            raise InvoiceSyncError(
                f"Unsupported outbox job_type '{job_type}'.",
                status_code=400,
                stage="validation",
                retryable=False,
            )

        sync_result = sync_invoice_to_qbo(
            connection=connection,
            invoice_id=entity_id,
            send_email=True,
        )
        now = datetime.now(timezone.utc)
        qbo_realm_id = sync_result.get("qbo_realm_id")
        qbo_entity_id = sync_result.get("qbo_invoice_id")

        cursor = connection.execute(
            """
            UPDATE quickbooks_outbox
            SET status = 'COMPLETED',
                qbo_realm_id = %s,
                qbo_entity_id = %s,
                completed_at = %s,
                last_error = NULL,
                locked_at = NULL,
                locked_by = NULL,
                updated_at = %s
            WHERE id = %s AND locked_by = %s AND status = 'PROCESSING'
            """,
            (qbo_realm_id, qbo_entity_id, now, now, job_id, worker_id),
        )
        if not cursor.rowcount or cursor.rowcount != 1:
            connection.rollback()
            logger.warning(
                "Fencing violation: Outbox job %s completion failed - expected locked_by=%s, status=PROCESSING. Rolled back.",
                job_id,
                worker_id,
            )
            return {
                "job_id": job_id,
                "invoice_id": entity_id,
                "status": "LOST_LOCK",
                "error": "Job ownership lost during processing",
            }

        _record_sync_state(
            connection,
            realm_id=qbo_realm_id,
            entity_type="INVOICE",
            last_status="SUCCESS",
            last_error=None,
            records_delta=1,
        )
        connection.commit()
        return {
            "job_id": job_id,
            "invoice_id": entity_id,
            "status": "COMPLETED",
            "attempts": attempts,
            "qbo_invoice_id": qbo_entity_id,
            "qbo_realm_id": qbo_realm_id,
        }

    except Exception as exc:
        safe_err = _sanitize_error(exc.message if isinstance(exc, InvoiceSyncError) else exc)
        now = datetime.now(timezone.utc)
        should_retry = attempts < max_attempts

        if should_retry:
            delay_seconds = compute_backoff_seconds(attempts, base_seconds=base_backoff_seconds)
            next_attempt = now + timedelta(seconds=delay_seconds)
            new_status = "RETRY"
        else:
            next_attempt = now
            new_status = "FAILED"

        cursor = connection.execute(
            """
            UPDATE quickbooks_outbox
            SET status = %s,
                last_error = %s,
                next_attempt_at = %s,
                locked_at = NULL,
                locked_by = NULL,
                updated_at = %s
            WHERE id = %s AND locked_by = %s AND status = 'PROCESSING'
            """,
            (new_status, safe_err, next_attempt, now, job_id, worker_id),
        )
        if not cursor.rowcount or cursor.rowcount != 1:
            connection.rollback()
            logger.warning(
                "Fencing violation: Outbox job %s failure update failed - expected locked_by=%s, status=PROCESSING. Rolled back.",
                job_id,
                worker_id,
            )
            return {
                "job_id": job_id,
                "invoice_id": entity_id,
                "status": "LOST_LOCK",
                "error": "Job ownership lost during failure update",
            }

        _record_sync_state(
            connection,
            realm_id=job.get("qbo_realm_id"),
            entity_type="INVOICE",
            last_status=new_status,
            last_error=safe_err,
            records_delta=0,
        )
        connection.commit()
        return {
            "job_id": job_id,
            "invoice_id": entity_id,
            "status": new_status,
            "attempts": attempts,
            "max_attempts": max_attempts,
            "next_attempt_at": next_attempt.isoformat(),
            "error": safe_err,
        }


def run_worker_once(
    connection_factory: Callable[[], Any],
    worker_id: Optional[str] = None,
    max_jobs: int = 25,
    base_backoff_seconds: int = 30,
) -> Dict[str, Any]:
    """
    Process currently due outbox jobs up to max_jobs and return an execution summary.
    Each job uses its own short claim/update transaction so workers never interfere.
    """
    locker = worker_id or _default_worker_id()
    summary: Dict[str, Any] = {
        "worker_id": locker,
        "processed": 0,
        "completed": 0,
        "retried": 0,
        "failed": 0,
        "details": [],
    }

    for _ in range(max(1, int(max_jobs))):
        conn = connection_factory()
        try:
            job = claim_next_outbox_job(conn, worker_id=locker)
            if not job:
                break
            outcome = process_outbox_job(
                conn,
                job,
                base_backoff_seconds=base_backoff_seconds,
            )
            summary["processed"] += 1
            st = outcome["status"]
            if st == "COMPLETED":
                summary["completed"] += 1
            elif st == "RETRY":
                summary["retried"] += 1
            else:
                summary["failed"] += 1
            summary["details"].append(outcome)
        finally:
            conn.close()

    return summary


def sync_single_invoice_on_demand(
    connection,
    invoice_id: str,
    worker_id: str = "admin-manual-sync",
) -> Dict[str, Any]:
    """
    Admin manual sync / retry entrypoint for a specific local invoice.
    Claims/locks the associated quickbooks_outbox row if present (rejecting 409 if
    a background worker is currently PROCESSING it), then executes sync_invoice_to_qbo.
    """
    now = datetime.now(timezone.utc)
    job = connection.execute(
        """
        SELECT *
        FROM quickbooks_outbox
        WHERE entity_type = 'INVOICE' AND entity_id = %s
        ORDER BY created_at DESC
        LIMIT 1
        FOR UPDATE
        """,
        (invoice_id,),
    ).fetchone()

    if job and job["status"] == "PROCESSING":
        connection.rollback()
        raise InvoiceSyncError(
            f"Invoice '{invoice_id}' is currently being processed by another worker.",
            status_code=409,
            stage="outbox",
            retryable=True,
        )

    if job:
        next_attempt_count = (
            1 if job["status"] in ("FAILED", "COMPLETED") else int(job.get("attempts") or 0) + 1
        )
        max_attempts = max(int(job.get("max_attempts") or 5), next_attempt_count)
        claimed = connection.execute(
            """
            UPDATE quickbooks_outbox
            SET status = 'PROCESSING',
                attempts = %s,
                max_attempts = %s,
                locked_at = %s,
                locked_by = %s,
                updated_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (next_attempt_count, max_attempts, now, worker_id, now, job["id"]),
        ).fetchone()
        connection.commit()

        try:
            sync_result = sync_invoice_to_qbo(connection, invoice_id=invoice_id, send_email=True)
            done_at = datetime.now(timezone.utc)
            cursor = connection.execute(
                """
                UPDATE quickbooks_outbox
                SET status = 'COMPLETED',
                    qbo_realm_id = %s,
                    qbo_entity_id = %s,
                    completed_at = %s,
                    last_error = NULL,
                    locked_at = NULL,
                    locked_by = NULL,
                    updated_at = %s
                WHERE id = %s AND locked_by = %s AND status = 'PROCESSING'
                """,
                (
                    sync_result.get("qbo_realm_id"),
                    sync_result.get("qbo_invoice_id"),
                    done_at,
                    done_at,
                    claimed["id"],
                    worker_id,
                ),
            )
            if not cursor.rowcount or cursor.rowcount != 1:
                connection.rollback()
                raise InvoiceSyncError(
                    f"Fencing violation: Job {claimed['id']} ownership lost during on-demand sync.",
                    status_code=409,
                    stage="fencing",
                )
            _record_sync_state(
                connection,
                realm_id=sync_result.get("qbo_realm_id"),
                entity_type="INVOICE",
                last_status="SUCCESS",
                last_error=None,
                records_delta=1,
            )
            connection.commit()
            return sync_result
        except InvoiceSyncError as err:
            fail_at = datetime.now(timezone.utc)
            new_status = "FAILED" if claimed["attempts"] >= claimed["max_attempts"] else "RETRY"
            next_retry = fail_at + timedelta(
                seconds=compute_backoff_seconds(claimed["attempts"])
            )
            cursor = connection.execute(
                """
                UPDATE quickbooks_outbox
                SET status = %s,
                    last_error = %s,
                    next_attempt_at = %s,
                    locked_at = NULL,
                    locked_by = NULL,
                    updated_at = %s
                WHERE id = %s AND locked_by = %s AND status = 'PROCESSING'
                """,
                (new_status, _sanitize_error(err.message), next_retry, fail_at, claimed["id"], worker_id),
            )
            if not cursor.rowcount or cursor.rowcount != 1:
                connection.rollback()
                logger.warning(
                    "Fencing violation: Job %s failure update lost ownership during on-demand sync.",
                    claimed["id"],
                )
            connection.commit()
            raise
    else:
        connection.commit()
        return sync_invoice_to_qbo(connection, invoice_id=invoice_id, send_email=True)


def sync_payments_worker_pass(
    connection_factory: Callable[[], Any],
    realm_id: Optional[str] = None,
    full_sync: bool = False,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Executes a QuickBooks payment synchronization pass safely within worker lifecycle,
    guaranteed to be mutually exclusive via PostgreSQL advisory lock 847291038592.
    """
    from .qbo_payment_sync import sync_all_payments_from_qbo

    def _do_sync():
        conn = connection_factory()
        try:
            return sync_all_payments_from_qbo(conn, realm_id=realm_id, full_sync=full_sync)
        finally:
            conn.close()

    return execute_with_payment_lock(_do_sync, config=config)


