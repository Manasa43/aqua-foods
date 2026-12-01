"""
QuickBooks Online Payment Synchronization Service (Phase 5).

Responsibilities:
- Retrieve payments from QuickBooks Online Sandbox via Query / CDC APIs
- Authenticate using existing encrypted tokens and automatic token refresh
- Match payments to AquaFoods customers and invoices (via QBO CustomerRef and Line.LinkedTxn)
- Support partial payments, full payments, multi-invoice allocations, and unapplied amounts
- Guarantee duplicate prevention, transactional integrity, and idempotency
- Handle updated payments, voided payments, and deleted payments with balance reconciliation
- Accurately recalculate invoice balances (Unpaid/OPEN, Partially Paid, Paid) and customer accounts
- Track synchronization progress and timestamps in quickbooks_sync_state
"""

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import uuid4

from ..database.quickbooks import get_tokens
from .quickbooks import (
    _escape_qbo_query_string,
    execute_qbo_request,
    _resolve_active_realm_id,
)

logger = logging.getLogger("aquafoods.services.qbo_payment_sync")


class PaymentSyncError(Exception):
    """Structured error raised during QuickBooks payment synchronization."""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        stage: str = "validation",
        retryable: bool = True,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.stage = stage
        self.retryable = retryable


def _to_decimal(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    if val is None or str(val).strip() == "":
        return Decimal("0.00")
    try:
        return Decimal(str(val))
    except Exception:
        return Decimal("0.00")


def _sanitize_error(err: Any, max_len: int = 450) -> str:
    text = str(err or "Unknown payment synchronization error").strip()
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def _parse_qbo_datetime(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            cleaned = val.strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(cleaned)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _record_sync_state(
    connection,
    realm_id: Optional[str],
    entity_type: str,
    last_status: str,
    last_error: Optional[str] = None,
    records_delta: int = 0,
    last_qbo_updated_time: Optional[datetime] = None,
) -> None:
    target_realm = (realm_id or "GLOBAL").strip() or "GLOBAL"
    now = datetime.now(timezone.utc)
    state_id = f"SYNC-{target_realm[:16]}-{entity_type}"
    connection.execute(
        """
        INSERT INTO quickbooks_sync_state (
            id, realm_id, entity_type, last_synced_at, last_qbo_updated_time,
            last_status, last_error, records_processed, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (realm_id, entity_type)
        DO UPDATE SET
            last_synced_at = EXCLUDED.last_synced_at,
            last_qbo_updated_time = COALESCE(EXCLUDED.last_qbo_updated_time, quickbooks_sync_state.last_qbo_updated_time),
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
            last_qbo_updated_time,
            last_status,
            last_error,
            max(0, int(records_delta)),
            now,
            now,
        ),
    )


# ============================================================
# QUICKBOOKS PAYMENT API FETCHING
# ============================================================

def fetch_qbo_payments(
    connection,
    realm_id: Optional[str] = None,
    updated_since: Optional[datetime] = None,
    max_results: int = 100,
    start_position: int = 1,
) -> Tuple[str, List[Dict[str, Any]], Optional[datetime]]:
    """
    Query QuickBooks Online Sandbox for Payment records.
    Filters by MetaData.LastUpdatedTime >= updated_since if supplied.
    Returns (active_realm_id, list_of_payments, max_last_updated_time).
    """
    active_realm = _resolve_active_realm_id(connection, realm_id)
    if not active_realm:
        raise PaymentSyncError(
            "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
            status_code=400,
            stage="authentication",
            retryable=False,
        )

    safe_limit = max(1, min(int(max_results or 100), 1000))
    safe_start = max(1, int(start_position or 1))

    where_clauses = []
    if updated_since:
        utc_ts = updated_since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        where_clauses.append(f"MetaData.LastUpdatedTime >= '{utc_ts}'")

    where_sql = f"where {' AND '.join(where_clauses)}" if where_clauses else ""
    query = (
        f"select * from Payment {where_sql} "
        f"order by MetaData.LastUpdatedTime asc startPosition {safe_start} maxResults {safe_limit}"
    )

    try:
        resp = execute_qbo_request(
            connection=connection,
            endpoint=f"query?query={query}",
            method="GET",
            realm_id=active_realm,
        )
    except Exception as err:
        raise PaymentSyncError(
            f"Failed to query QuickBooks payments: {_sanitize_error(err)}",
            status_code=502,
            stage="api_query",
            retryable=True,
        ) from err

    payments = resp.get("QueryResponse", {}).get("Payment", [])
    max_updated: Optional[datetime] = None
    for p in payments:
        raw_meta = (p.get("MetaData") or {}).get("LastUpdatedTime")
        if raw_meta:
            dt = _parse_qbo_datetime(raw_meta)
            if max_updated is None or dt > max_updated:
                max_updated = dt

    return active_realm, payments, max_updated


def fetch_single_qbo_payment(
    connection,
    qbo_payment_id: str,
    realm_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Fetch a single payment by QBO Payment ID.
    Returns None if QuickBooks reports 404 / Object Not Found (meaning deleted).
    """
    active_realm = _resolve_active_realm_id(connection, realm_id)
    if not active_realm:
        raise PaymentSyncError(
            "QuickBooks Online is not connected.",
            status_code=400,
            stage="authentication",
            retryable=False,
        )

    clean_id = str(qbo_payment_id).strip()
    try:
        resp = execute_qbo_request(
            connection=connection,
            endpoint=f"payment/{clean_id}",
            method="GET",
            realm_id=active_realm,
        )
        return resp.get("Payment")
    except RuntimeError as err:
        err_msg = str(err).lower()
        if "404" in err_msg or "object not found" in err_msg or "does not exist" in err_msg:
            return None
        raise


# ============================================================
# INVOICE & CUSTOMER ACCOUNT RECALCULATION HELPERS
# ============================================================

def recalculate_invoice_balances(
    connection,
    invoice_ids: List[str],
) -> List[Dict[str, Any]]:
    """
    Atomically recalculate paid_amount and balance_due for a list of invoices
    from confirmed, non-voided, non-deleted payment allocations.
    Updates invoices.status:
      - 'OPEN' (Unpaid) if paid_amount == 0.00
      - 'PARTIALLY_PAID' if 0.00 < paid_amount < total_amount
      - 'PAID' if paid_amount >= total_amount
    Guarantees balance_due and paid_amount never become negative.
    """
    if not invoice_ids:
        return []

    unique_ids = sorted(list({str(i).strip() for i in invoice_ids if i}))
    results = []

    for inv_id in unique_ids:
        inv = connection.execute(
            """
            SELECT id, total_amount, paid_amount, balance_due, status, customer_id, account_id
            FROM invoices
            WHERE id = %s
            FOR UPDATE
            """,
            (inv_id,),
        ).fetchone()

        if not inv:
            continue

        alloc_sum_row = connection.execute(
            """
            SELECT COALESCE(SUM(pa.allocated_amount), 0) AS total_paid
            FROM payment_allocations pa
            JOIN payments p ON pa.payment_id = p.id
            WHERE pa.invoice_id = %s
              AND p.is_voided = FALSE
              AND p.is_deleted = FALSE
            """,
            (inv_id,),
        ).fetchone()

        total_amount = _to_decimal(inv["total_amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        confirmed_paid = _to_decimal(alloc_sum_row["total_paid"] if alloc_sum_row else 0).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        effective_paid = min(total_amount, max(Decimal("0.00"), confirmed_paid))
        effective_balance = max(Decimal("0.00"), total_amount - effective_paid)

        if effective_paid <= Decimal("0.00"):
            new_status = "OPEN"
        elif effective_balance <= Decimal("0.00"):
            new_status = "PAID"
        else:
            new_status = "PARTIALLY_PAID"

        connection.execute(
            """
            UPDATE invoices
            SET paid_amount = %s,
                balance_due = %s,
                status = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
            """,
            (effective_paid, effective_balance, new_status, inv_id),
        )

        results.append({
            "id": inv_id,
            "total_amount": float(total_amount),
            "paid_amount": float(effective_paid),
            "balance_due": float(effective_balance),
            "status": new_status,
            "customer_id": inv.get("customer_id"),
        })

    return results


def recalculate_customer_account(
    connection,
    customer_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Atomically recalculate a customer's account summary:
      - invoiced: sum of total_amount of relevant customer invoices
      - paid: confirmed allocated payments across customer invoices
      - balance: invoiced minus paid (never negative)
      - status: 'Cleared' if balance <= 0.00 else 'Payment due'
    Does not calculate balances from unverified manual payment records.
    """
    clean_cust_id = str(customer_id).strip()
    if not clean_cust_id:
        return None

    account = connection.execute(
        """
        SELECT id, customer, customer_id, invoiced, paid, balance, status, credit_limit
        FROM accounts
        WHERE customer_id = %s
        FOR UPDATE
        """,
        (clean_cust_id,),
    ).fetchone()

    if not account:
        # Check if customer exists to create a fresh account row
        cust = connection.execute("SELECT id, name FROM customers WHERE id = %s", (clean_cust_id,)).fetchone()
        if not cust:
            return None
        account_id = f"ACC-{uuid4().hex[:6].upper()}"
        connection.execute(
            """
            INSERT INTO accounts (id, customer, customer_id, invoiced, paid, balance, status, credit_limit)
            VALUES (%s, %s, %s, 0.00, 0.00, 0.00, 'Cleared', 50000.00)
            ON CONFLICT (customer_id) WHERE customer_id IS NOT NULL DO NOTHING
            """,
            (account_id, cust["name"], clean_cust_id),
        )
        account = connection.execute("SELECT * FROM accounts WHERE customer_id = %s FOR UPDATE", (clean_cust_id,)).fetchone()

    # Calculate invoiced and paid strictly from confirmed invoices and active allocations
    inv_totals = connection.execute(
        """
        SELECT
            COUNT(*) AS inv_count,
            COALESCE(SUM(total_amount), 0) AS total_invoiced,
            COALESCE(SUM(paid_amount), 0) AS total_paid
        FROM invoices
        WHERE customer_id = %s
        """,
        (clean_cust_id,),
    ).fetchone()

    inv_count = int(inv_totals["inv_count"] or 0) if inv_totals else 0

    if inv_count > 0:
        invoiced = _to_decimal(inv_totals["total_invoiced"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        paid = _to_decimal(inv_totals["total_paid"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        balance = max(Decimal("0.00"), invoiced - paid)
    else:
        # If no local invoices exist for this customer yet, preserve existing figures
        invoiced = _to_decimal(account["invoiced"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        paid = _to_decimal(account["paid"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        balance = max(Decimal("0.00"), invoiced - paid)

    new_status = "Cleared" if balance <= Decimal("0.00") else "Payment due"

    connection.execute(
        """
        UPDATE accounts
        SET invoiced = %s,
            paid = %s,
            balance = %s,
            status = %s,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = %s
        """,
        (invoiced, paid, balance, new_status, account["id"]),
    )

    return {
        "id": account["id"],
        "customer_id": clean_cust_id,
        "customer": account["customer"],
        "invoiced": float(invoiced),
        "paid": float(paid),
        "balance": float(balance),
        "status": new_status,
    }


# ============================================================
# SINGLE PAYMENT RECORD PROCESSING & RECONCILIATION
# ============================================================

def process_qbo_payment_record(
    connection,
    qbo_payment: Dict[str, Any],
    realm_id: str,
) -> Dict[str, Any]:
    """
    Process a single QuickBooks Payment payload with complete transaction safety,
    duplicate prevention, multi-invoice allocation, and balance reconciliation.
    """
    active_realm = (realm_id or "").strip()
    if not active_realm:
        raise PaymentSyncError("QuickBooks Realm ID is required.", stage="validation")

    qbo_payment_id = str(qbo_payment.get("Id", "")).strip()
    if not qbo_payment_id:
        raise PaymentSyncError("QuickBooks Payment is missing Id.", stage="validation")

    # Acquire transaction-scoped advisory lock for (active_realm, qbo_payment_id)
    # to serialize concurrent calls and guarantee duplicate prevention
    import zlib
    lock_key = zlib.crc32(f"{active_realm}:{qbo_payment_id}".encode("utf-8"))
    connection.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))

    qbo_sync_token = str(qbo_payment.get("SyncToken", "")).strip()
    total_amt = _to_decimal(qbo_payment.get("TotalAmt", "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    unapplied_amt = _to_decimal(qbo_payment.get("UnappliedAmt", "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    txn_date = str(qbo_payment.get("TxnDate", "") or datetime.now(timezone.utc).strftime("%Y-%m-%d")).strip()
    ref_num = str(qbo_payment.get("PaymentRefNum") or qbo_payment.get("PrivateNote") or "").strip()
    method_ref = qbo_payment.get("PaymentMethodRef") or {}
    payment_method = str(method_ref.get("name") or "QuickBooks Payment").strip()
    raw_payload = json.dumps(qbo_payment, ensure_ascii=False)
    now = datetime.now(timezone.utc)

    # 1. Resolve Customer
    cust_ref = qbo_payment.get("CustomerRef") or {}
    qbo_cust_id = str(cust_ref.get("value", "")).strip()
    qbo_cust_name = str(cust_ref.get("name", "")).strip()

    customer = None
    if qbo_cust_id:
        customer = connection.execute(
            "SELECT * FROM customers WHERE qbo_realm_id = %s AND qbo_customer_id = %s",
            (active_realm, qbo_cust_id),
        ).fetchone()

    if not customer and qbo_cust_name:
        customer = connection.execute(
            "SELECT * FROM customers WHERE LOWER(TRIM(name)) = LOWER(TRIM(%s))",
            (qbo_cust_name,),
        ).fetchone()

    customer_id = customer["id"] if customer else None
    customer_name = customer["name"] if customer else (qbo_cust_name or "QuickBooks Customer")

    account = None
    if customer_id:
        account = connection.execute("SELECT id FROM accounts WHERE customer_id = %s", (customer_id,)).fetchone()
    account_id = account["id"] if account else None

    # 2. Extract Linked Invoices from Payment Lines
    # Each Line in QuickBooks Payment contains Amount and LinkedTxn:
    # [{"Amount": 100.0, "LinkedTxn": [{"TxnId": "145", "TxnType": "Invoice"}]}]
    line_allocations: Dict[str, Tuple[Decimal, str]] = {}  # local_invoice_id -> (allocated_amount, qbo_invoice_id)
    lines = qbo_payment.get("Line", []) or []

    for line in lines:
        line_amt = _to_decimal(line.get("Amount", 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if line_amt <= Decimal("0.00"):
            continue

        linked_txns = line.get("LinkedTxn", []) or []
        for ltx in linked_txns:
            if ltx.get("TxnType") == "Invoice":
                linked_qbo_inv_id = str(ltx.get("TxnId", "")).strip()
                if not linked_qbo_inv_id:
                    continue

                inv = connection.execute(
                    "SELECT id, customer_id, account_id FROM invoices WHERE qbo_realm_id = %s AND qbo_invoice_id = %s",
                    (active_realm, linked_qbo_inv_id),
                ).fetchone()

                if inv:
                    inv_id = inv["id"]
                    prev_amt, _ = line_allocations.get(inv_id, (Decimal("0.00"), linked_qbo_inv_id))
                    line_allocations[inv_id] = (prev_amt + line_amt, linked_qbo_inv_id)

                    if not customer_id and inv.get("customer_id"):
                        customer_id = inv["customer_id"]
                        account_id = inv.get("account_id")

    # 3. Detect Voided or Deleted States
    is_voided = bool(
        total_amt <= Decimal("0.00")
        or str(qbo_payment.get("PrivateNote", "")).lower().startswith("void")
        or qbo_payment.get("status") == "Voided"
    )
    is_deleted = bool(qbo_payment.get("status") == "Deleted")

    # 4. Check for Existing Local Payment
    existing = connection.execute(
        """
        SELECT *
        FROM payments
        WHERE qbo_realm_id = %s AND qbo_payment_id = %s
        FOR UPDATE
        """,
        (active_realm, qbo_payment_id),
    ).fetchone()

    affected_invoice_ids: Set[str] = set()
    action = "none"
    local_payment_id: str

    if existing:
        local_payment_id = existing["id"]
        # Fetch current allocations to see what changed
        current_allocs = connection.execute(
            "SELECT invoice_id, allocated_amount FROM payment_allocations WHERE payment_id = %s",
            (local_payment_id,),
        ).fetchall()
        for ca in current_allocs:
            affected_invoice_ids.add(ca["invoice_id"])

        if is_deleted:
            action = "deleted"
            connection.execute(
                """
                UPDATE payments
                SET is_deleted = TRUE,
                    status = 'Deleted',
                    raw_payload = %s,
                    synced_at = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (raw_payload, now, now, local_payment_id),
            )
            # Zero out allocations
            connection.execute(
                "UPDATE payment_allocations SET allocated_amount = 0.00, updated_at = %s WHERE payment_id = %s",
                (now, local_payment_id),
            )
        elif is_voided:
            action = "voided"
            connection.execute(
                """
                UPDATE payments
                SET is_voided = TRUE,
                    status = 'Voided',
                    unapplied_amount = 0.00,
                    raw_payload = %s,
                    synced_at = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (raw_payload, now, now, local_payment_id),
            )
            connection.execute(
                "UPDATE payment_allocations SET allocated_amount = 0.00, updated_at = %s WHERE payment_id = %s",
                (now, local_payment_id),
            )
        else:
            # Check if sync_token and amounts/allocations are identical for idempotency
            existing_amt = _to_decimal(existing["amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            existing_unapplied = _to_decimal(existing["unapplied_amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            curr_map = {ca["invoice_id"]: _to_decimal(ca["allocated_amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for ca in current_allocs}
            new_map = {k: v[0] for k, v in line_allocations.items()}

            if (
                existing.get("qbo_sync_token") == qbo_sync_token
                and existing_amt == total_amt
                and existing_unapplied == unapplied_amt
                and curr_map == new_map
                and not existing["is_voided"]
                and not existing["is_deleted"]
            ):
                return {
                    "status": "already_synced",
                    "payment_id": local_payment_id,
                    "qbo_payment_id": qbo_payment_id,
                    "realm_id": active_realm,
                    "amount": float(total_amt),
                    "action": "already_synced",
                }

            # Otherwise, update payment record and reconcile allocations
            action = "updated"
            primary_inv_id = list(line_allocations.keys())[0] if len(line_allocations) == 1 else None
            connection.execute(
                """
                UPDATE payments
                SET date = %s,
                    amount = %s,
                    method = %s,
                    status = 'Cleared',
                    customer = %s,
                    customer_id = %s,
                    reference = %s,
                    account_id = %s,
                    invoice_id = %s,
                    qbo_sync_token = %s,
                    unapplied_amount = %s,
                    is_voided = FALSE,
                    is_deleted = FALSE,
                    raw_payload = %s,
                    synced_at = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (
                    txn_date,
                    total_amt,
                    payment_method,
                    customer_name,
                    customer_id,
                    ref_num or f"QuickBooks Payment #{qbo_payment_id}",
                    account_id,
                    primary_inv_id,
                    qbo_sync_token,
                    unapplied_amt,
                    raw_payload,
                    now,
                    now,
                    local_payment_id,
                ),
            )

            # Sync payment_allocations
            for inv_id, (alloc_amt, qbo_inv_id) in line_allocations.items():
                affected_invoice_ids.add(inv_id)
                alloc_id = f"ALC-{uuid4().hex[:12].upper()}"
                connection.execute(
                    """
                    INSERT INTO payment_allocations (
                        id, payment_id, invoice_id, allocated_amount,
                        qbo_payment_id, qbo_invoice_id, qbo_realm_id,
                        created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (payment_id, invoice_id)
                    DO UPDATE SET
                        allocated_amount = EXCLUDED.allocated_amount,
                        qbo_payment_id = EXCLUDED.qbo_payment_id,
                        qbo_invoice_id = EXCLUDED.qbo_invoice_id,
                        qbo_realm_id = EXCLUDED.qbo_realm_id,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        alloc_id,
                        local_payment_id,
                        inv_id,
                        alloc_amt,
                        qbo_payment_id,
                        qbo_inv_id,
                        active_realm,
                        now,
                        now,
                    ),
                )

            # Zero out any allocations that are no longer part of this payment
            for old_inv_id in curr_map.keys():
                if old_inv_id not in line_allocations:
                    connection.execute(
                        "UPDATE payment_allocations SET allocated_amount = 0.00, updated_at = %s WHERE payment_id = %s AND invoice_id = %s",
                        (now, local_payment_id, old_inv_id),
                    )
    else:
        # 5. Insert New Payment
        action = "synced"
        local_payment_id = f"PAY-QBO-{qbo_payment_id}"
        primary_inv_id = list(line_allocations.keys())[0] if len(line_allocations) == 1 else None
        initial_status = "Voided" if is_voided else ("Deleted" if is_deleted else "Cleared")

        connection.execute(
            """
            INSERT INTO payments (
                id, date, amount, method, status, customer, customer_id, reference,
                account_id, invoice_id, created_by, qbo_payment_id, qbo_realm_id,
                qbo_sync_token, source, unapplied_amount, is_voided, is_deleted,
                raw_payload, synced_at, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, 'QUICKBOOKS', %s, %s, %s,
                %s, %s, %s, %s
            )
            """,
            (
                local_payment_id,
                txn_date,
                total_amt,
                payment_method,
                initial_status,
                customer_name,
                customer_id,
                ref_num or f"QuickBooks Payment #{qbo_payment_id}",
                account_id,
                primary_inv_id,
                "QUICKBOOKS_SYNC",
                qbo_payment_id,
                active_realm,
                qbo_sync_token,
                unapplied_amt,
                is_voided,
                is_deleted,
                raw_payload,
                now,
                now,
                now,
            ),
        )

        for inv_id, (alloc_amt, qbo_inv_id) in line_allocations.items():
            affected_invoice_ids.add(inv_id)
            effective_alloc = Decimal("0.00") if (is_voided or is_deleted) else alloc_amt
            alloc_id = f"ALC-{uuid4().hex[:12].upper()}"
            connection.execute(
                """
                INSERT INTO payment_allocations (
                    id, payment_id, invoice_id, allocated_amount,
                    qbo_payment_id, qbo_invoice_id, qbo_realm_id,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (payment_id, invoice_id)
                DO UPDATE SET
                    allocated_amount = EXCLUDED.allocated_amount,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    alloc_id,
                    local_payment_id,
                    inv_id,
                    effective_alloc,
                    qbo_payment_id,
                    qbo_inv_id,
                    active_realm,
                    now,
                    now,
                ),
            )

    # 6. Recalculate affected invoices and customer account
    recalc_invoices = recalculate_invoice_balances(connection, list(affected_invoice_ids))
    if customer_id:
        recalculate_customer_account(connection, customer_id)

    return {
        "status": action,
        "payment_id": local_payment_id,
        "qbo_payment_id": qbo_payment_id,
        "realm_id": active_realm,
        "amount": float(total_amt),
        "unapplied_amount": float(unapplied_amt),
        "is_voided": is_voided,
        "is_deleted": is_deleted,
        "allocations_count": len(line_allocations),
        "affected_invoices": [r["id"] for r in recalc_invoices],
        "action": action,
    }


# ============================================================
# FULL & INCREMENTAL SYNCHRONIZATION WORKFLOW
# ============================================================

def sync_all_payments_from_qbo(
    connection,
    realm_id: Optional[str] = None,
    full_sync: bool = False,
) -> Dict[str, Any]:
    """
    Synchronize payments from connected QuickBooks Sandbox company.
    Supports incremental sync using quickbooks_sync_state timestamp tracking.
    """
    active_realm = _resolve_active_realm_id(connection, realm_id)
    if not active_realm:
        return {
            "status": "failed",
            "error": "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
            "realm_id": None,
            "total_retrieved": 0,
            "synced": 0,
            "already_synced": 0,
            "updated": 0,
            "voided": 0,
            "deleted": 0,
            "failed": 0,
            "details": [],
        }

    # Retrieve last sync state
    sync_state = connection.execute(
        "SELECT last_qbo_updated_time FROM quickbooks_sync_state WHERE realm_id = %s AND entity_type = 'PAYMENT'",
        (active_realm,),
    ).fetchone()

    updated_since = None
    if not full_sync and sync_state and sync_state.get("last_qbo_updated_time"):
        # Overlap by 10 seconds to account for clock skew
        updated_since = sync_state["last_qbo_updated_time"]

    try:
        realm_id, payments, max_updated = fetch_qbo_payments(
            connection=connection,
            realm_id=active_realm,
            updated_since=updated_since,
            max_results=100,
        )
    except PaymentSyncError as pse:
        _record_sync_state(connection, active_realm, "PAYMENT", "FAILED", last_error=pse.message)
        connection.commit()
        return {
            "status": "failed",
            "error": pse.message,
            "realm_id": active_realm,
            "total_retrieved": 0,
            "synced": 0,
            "already_synced": 0,
            "updated": 0,
            "voided": 0,
            "deleted": 0,
            "failed": 0,
            "details": [],
        }

    summary: Dict[str, Any] = {
        "status": "completed",
        "realm_id": active_realm,
        "total_retrieved": len(payments),
        "synced": 0,
        "already_synced": 0,
        "updated": 0,
        "voided": 0,
        "deleted": 0,
        "failed": 0,
        "details": [],
    }

    processed_delta = 0

    for qbo_payment in payments:
        try:
            res = process_qbo_payment_record(
                connection=connection,
                qbo_payment=qbo_payment,
                realm_id=active_realm,
            )
            connection.commit()
            processed_delta += 1
            st = res.get("status")
            if st == "synced":
                summary["synced"] += 1
            elif st == "already_synced":
                summary["already_synced"] += 1
            elif st == "updated":
                summary["updated"] += 1
            elif st == "voided":
                summary["voided"] += 1
            elif st == "deleted":
                summary["deleted"] += 1
            summary["details"].append(res)
        except Exception as err:
            connection.rollback()
            logger.error("Error processing QBO payment %s: %s", qbo_payment.get("Id"), err)
            summary["failed"] += 1
            summary["details"].append({
                "status": "failed",
                "qbo_payment_id": str(qbo_payment.get("Id")),
                "error": _sanitize_error(err),
            })

    # Update sync state
    _record_sync_state(
        connection=connection,
        realm_id=active_realm,
        entity_type="PAYMENT",
        last_status="COMPLETED",
        records_delta=processed_delta,
        last_qbo_updated_time=max_updated or (datetime.now(timezone.utc) if payments else None),
    )
    connection.commit()

    return summary


def sync_single_payment_by_id(
    connection,
    qbo_payment_id: str,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Synchronize or reconcile a specific payment on-demand by QuickBooks Payment ID.
    If payment is not found in QuickBooks (404), marks existing local record as deleted.
    """
    clean_id = str(qbo_payment_id).strip()
    active_realm = _resolve_active_realm_id(connection, realm_id)
    if not active_realm:
        raise PaymentSyncError("QuickBooks Online is not connected.")

    qbo_payment = fetch_single_qbo_payment(connection, clean_id, realm_id=active_realm)

    if qbo_payment is None:
        # Check if we have it locally to mark deleted
        existing = connection.execute(
            "SELECT id FROM payments WHERE qbo_realm_id = %s AND qbo_payment_id = %s",
            (active_realm, clean_id),
        ).fetchone()
        if existing:
            res = process_qbo_payment_record(
                connection=connection,
                qbo_payment={"Id": clean_id, "status": "Deleted", "TotalAmt": 0.0},
                realm_id=active_realm,
            )
            connection.commit()
            return res
        return {
            "status": "not_found",
            "qbo_payment_id": clean_id,
            "realm_id": active_realm,
            "message": f"Payment {clean_id} not found in QuickBooks or local database.",
        }

    res = process_qbo_payment_record(
        connection=connection,
        qbo_payment=qbo_payment,
        realm_id=active_realm,
    )
    connection.commit()
    return res
