"""
QuickBooks Online Invoice Creation & Email Sending Service (Phase 4).

Responsibilities:
- Strict validation of customer & product QuickBooks mappings in the active realm
- Local subtotal/total verification against approved order quantity and unit price
- Idempotent QuickBooks Invoice creation (checks local state and remote DocNumber+CustomerRef)
- Safe reconciliation on uncertain/timeout/duplicate API responses
- Separate QuickBooks Invoice email-sending operation with explicit confirmation tracking
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Optional
from urllib.parse import quote

from ..database.quickbooks import get_tokens
from ..database.repository import get_customer_by_id, get_invoice_by_id, get_product_by_id
from .quickbooks import _escape_qbo_query_string, execute_qbo_request

logger = logging.getLogger("aquafoods.services.qbo_invoice_sync")


class InvoiceSyncError(Exception):
    """Structured error raised during QuickBooks invoice creation or email sending."""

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


def _sanitize_error(err: Any, max_len: int = 450) -> str:
    text = str(err or "Unknown synchronization error").strip()
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def _to_decimal(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val if val is not None else "0"))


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


def _find_existing_qbo_invoice(
    connection,
    doc_number: str,
    qbo_customer_id: str,
    realm_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Query QuickBooks by DocNumber and match strictly against CustomerRef.value
    to guarantee duplicate-free invoice creation across retries and uncertain responses.
    """
    clean_doc = (doc_number or "").strip()
    if not clean_doc:
        return None

    escaped_doc = _escape_qbo_query_string(clean_doc)
    query = f"select * from Invoice where DocNumber = '{escaped_doc}'"
    resp = execute_qbo_request(
        connection=connection,
        endpoint=f"query?query={query}",
        method="GET",
        realm_id=realm_id,
    )
    candidates = resp.get("QueryResponse", {}).get("Invoice", [])
    for inv in candidates:
        cust_ref = str((inv.get("CustomerRef") or {}).get("value", "")).strip()
        inv_doc = str(inv.get("DocNumber", "")).strip()
        if cust_ref == str(qbo_customer_id).strip() and inv_doc == clean_doc:
            return inv
    return None


def _update_invoice_sync_error(
    connection,
    invoice_id: str,
    sync_status: Optional[str],
    email_status: Optional[str],
    error_message: str,
    recipient_email: Optional[str] = None,
) -> None:
    safe_err = _sanitize_error(error_message)
    now = datetime.now(timezone.utc)
    if sync_status is not None and email_status is not None:
        connection.execute(
            """
            UPDATE invoices
            SET qbo_sync_status = %s,
                qbo_email_status = %s,
                qbo_last_error = %s,
                qbo_email_recipient = COALESCE(%s, qbo_email_recipient),
                updated_at = %s
            WHERE id = %s
            """,
            (sync_status, email_status, safe_err, recipient_email, now, invoice_id),
        )
    elif sync_status is not None:
        connection.execute(
            """
            UPDATE invoices
            SET qbo_sync_status = %s,
                qbo_last_error = %s,
                updated_at = %s
            WHERE id = %s
            """,
            (sync_status, safe_err, now, invoice_id),
        )
    elif email_status is not None:
        connection.execute(
            """
            UPDATE invoices
            SET qbo_email_status = %s,
                qbo_last_error = %s,
                qbo_email_recipient = COALESCE(%s, qbo_email_recipient),
                updated_at = %s
            WHERE id = %s
            """,
            (email_status, safe_err, recipient_email, now, invoice_id),
        )
    connection.commit()


def _validate_prerequisites(connection, invoice_row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validate QuickBooks connection, customer mapping, product item mapping, and financial math.
    Never creates an invoice with missing or mismatched references.
    """
    token_record = get_tokens(connection, decrypt=False)
    if not token_record:
        raise InvoiceSyncError(
            "QuickBooks Online is not connected. Please connect QuickBooks Sandbox first.",
            status_code=400,
            stage="validation",
            retryable=True,
        )
    active_realm_id = token_record["realm_id"].strip()

    order = connection.execute(
        "SELECT * FROM orders WHERE id = %s",
        (invoice_row["order_id"],),
    ).fetchone()
    if not order:
        raise InvoiceSyncError(
            f"Linked order '{invoice_row['order_id']}' was not found.",
            status_code=404,
            stage="validation",
            retryable=False,
        )
    if str(order.get("status") or "") != "Approved":
        raise InvoiceSyncError(
            f"Order '{order['id']}' must be Approved before syncing invoice (current: '{order.get('status')}').",
            status_code=400,
            stage="validation",
            retryable=False,
        )

    customer = get_customer_by_id(connection, invoice_row["customer_id"])
    if not customer:
        raise InvoiceSyncError(
            f"Customer '{invoice_row['customer_id']}' not found.",
            status_code=404,
            stage="validation",
            retryable=False,
        )
    qbo_customer_id = str(customer.get("qbo_customer_id") or "").strip()
    customer_realm = str(customer.get("qbo_realm_id") or "").strip()
    if not qbo_customer_id or customer_realm != active_realm_id:
        raise InvoiceSyncError(
            f"Customer '{customer.get('name') or customer['id']}' ({customer['id']}) is not synced/mapped "
            f"to QuickBooks Realm '{active_realm_id}'. Sync customers before creating invoice.",
            status_code=400,
            stage="validation",
            retryable=True,
        )

    product = get_product_by_id(connection, invoice_row["product_id"])
    if not product:
        raise InvoiceSyncError(
            f"Product '{invoice_row['product_id']}' not found.",
            status_code=404,
            stage="validation",
            retryable=False,
        )
    qbo_item_id = str(product.get("qbo_item_id") or "").strip()
    product_realm = str(product.get("qbo_realm_id") or "").strip()
    if not qbo_item_id or product_realm != active_realm_id:
        raise InvoiceSyncError(
            f"Product '{product.get('name') or product['id']}' ({product['id']}) is not mapped "
            f"to a QuickBooks Item in Realm '{active_realm_id}'. Map product in Product Master first.",
            status_code=400,
            stage="validation",
            retryable=True,
        )

    quantity = _to_decimal(invoice_row.get("quantity"))
    unit_price = _to_decimal(invoice_row.get("unit_price"))
    total_amount = _to_decimal(invoice_row.get("total_amount")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if quantity <= Decimal("0.00") or unit_price < Decimal("0.00"):
        raise InvoiceSyncError(
            "Invoice quantity must be positive and unit price cannot be negative.",
            status_code=400,
            stage="validation",
            retryable=False,
        )

    subtotal = (quantity * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if abs(subtotal - total_amount) > Decimal("0.01"):
        raise InvoiceSyncError(
            f"Invoice total ({total_amount}) does not match quantity ({quantity}) * unit price ({unit_price}) = {subtotal}.",
            status_code=400,
            stage="validation",
            retryable=False,
        )

    doc_number = str(invoice_row["invoice_number"]).strip()[:21]
    if not doc_number:
        raise InvoiceSyncError(
            "Local invoice_number is missing.",
            status_code=400,
            stage="validation",
            retryable=False,
        )

    return {
        "realm_id": active_realm_id,
        "order": order,
        "customer": customer,
        "product": product,
        "qbo_customer_id": qbo_customer_id,
        "qbo_item_id": qbo_item_id,
        "quantity": quantity,
        "unit_price": unit_price,
        "subtotal": subtotal,
        "total_amount": total_amount,
        "doc_number": doc_number,
    }


def _persist_created_invoice(
    connection,
    invoice_id: str,
    order_id: str,
    qbo_invoice: Dict[str, Any],
    realm_id: str,
    fallback_doc_number: str,
) -> None:
    qbo_invoice_id = str(qbo_invoice.get("Id", "")).strip()
    if not qbo_invoice_id:
        raise InvoiceSyncError(
            "QuickBooks response did not contain a valid Invoice Id.",
            status_code=502,
            stage="create",
            retryable=True,
        )

    sync_token = str(qbo_invoice.get("SyncToken", "0")).strip() or "0"
    doc_number = str(qbo_invoice.get("DocNumber") or fallback_doc_number).strip()
    now = datetime.now(timezone.utc)

    connection.execute(
        """
        UPDATE invoices
        SET qbo_invoice_id = %s,
            qbo_realm_id = %s,
            qbo_sync_token = %s,
            qbo_doc_number = %s,
            qbo_sync_status = 'SYNCED',
            qbo_synced_at = COALESCE(qbo_synced_at, %s),
            qbo_last_error = NULL,
            updated_at = %s
        WHERE id = %s
        """,
        (qbo_invoice_id, realm_id, sync_token, doc_number, now, now, invoice_id),
    )
    connection.execute(
        """
        UPDATE orders
        SET qbo_invoice_id = %s,
            updated_at = %s
        WHERE id = %s
        """,
        (qbo_invoice_id, now, order_id),
    )
    connection.commit()


def sync_invoice_to_qbo(
    connection,
    invoice_id: str,
    send_email: bool = True,
) -> Dict[str, Any]:
    """
    Synchronize a local AquaFoods invoice to QuickBooks Online Sandbox and optionally
    trigger QuickBooks invoice email delivery.

    Idempotency guarantees:
    - If already created in the active QuickBooks realm, skips invoice creation.
    - Before creating remotely, queries QuickBooks by (DocNumber, CustomerRef).
    - On uncertain/network/timeout/duplicate errors during POST /invoice, reconciles
      against QuickBooks before marking failure so retries never create duplicates.
    - Commits creation state immediately prior to email dispatch so an email failure
      can be retried independently without recreating the invoice.
    """
    invoice_row = connection.execute(
        "SELECT * FROM invoices WHERE id = %s",
        (invoice_id,),
    ).fetchone()
    if not invoice_row:
        raise InvoiceSyncError(f"Invoice '{invoice_id}' not found.", status_code=404, stage="validation", retryable=False)

    already_created_remotely = bool(
        invoice_row.get("qbo_invoice_id")
        and invoice_row.get("qbo_realm_id")
        and invoice_row.get("qbo_sync_status") == "SYNCED"
    )
    already_emailed = invoice_row.get("qbo_email_status") == "SENT"

    if already_created_remotely and (not send_email or already_emailed):
        return {
            "status": "already_synced",
            "invoice": get_invoice_by_id(connection, invoice_id),
            "qbo_invoice_id": invoice_row["qbo_invoice_id"],
            "qbo_realm_id": invoice_row["qbo_realm_id"],
            "email_sent": already_emailed,
        }

    # Validate active QBO connection, customer/product mappings, and amounts
    try:
        ctx = _validate_prerequisites(connection, invoice_row)
    except InvoiceSyncError as err:
        _update_invoice_sync_error(
            connection,
            invoice_id=invoice_id,
            sync_status=None if already_created_remotely else "FAILED",
            email_status="FAILED" if already_created_remotely and send_email and not already_emailed else None,
            error_message=err.message,
        )
        raise

    active_realm_id = ctx["realm_id"]
    customer = ctx["customer"]
    product = ctx["product"]
    order = ctx["order"]
    doc_number = ctx["doc_number"]
    qbo_customer_id = ctx["qbo_customer_id"]
    qbo_item_id = ctx["qbo_item_id"]

    # Check if realm matches if previously synced to a different realm
    same_realm_synced = bool(
        invoice_row.get("qbo_invoice_id")
        and invoice_row.get("qbo_realm_id") == active_realm_id
    )

    qbo_invoice_id = str(invoice_row.get("qbo_invoice_id") or "").strip()
    creation_action = "already_created"

    # 1. CREATE INVOICE IN QUICKBOOKS (only if not already created in this realm)
    if not same_realm_synced:
        existing_remote = None
        try:
            existing_remote = _find_existing_qbo_invoice(
                connection=connection,
                doc_number=doc_number,
                qbo_customer_id=qbo_customer_id,
                realm_id=active_realm_id,
            )
        except Exception as lookup_err:
            logger.warning(
                "Pre-create QBO invoice lookup failed for %s: %s",
                invoice_id,
                lookup_err,
            )

        if existing_remote is not None:
            _persist_created_invoice(
                connection,
                invoice_id=invoice_id,
                order_id=order["id"],
                qbo_invoice=existing_remote,
                realm_id=active_realm_id,
                fallback_doc_number=doc_number,
            )
            qbo_invoice_id = str(existing_remote["Id"]).strip()
            creation_action = "reconciled_existing"
        else:
            issued_dt = _parse_qbo_datetime(invoice_row.get("issued_at"))
            txn_date = issued_dt.date().isoformat()
            customer_email = (customer.get("email") or "").strip()

            qbo_payload: Dict[str, Any] = {
                "DocNumber": doc_number,
                "TxnDate": txn_date,
                "CustomerRef": {"value": qbo_customer_id},
                "Line": [
                    {
                        "DetailType": "SalesItemLineDetail",
                        "Amount": float(ctx["subtotal"]),
                        "Description": (
                            f"{product.get('name', product['id'])} "
                            f"({float(ctx['quantity']):g} {order.get('unit') or product.get('unit') or 'kg'}) "
                            f"- Order {order['id']}"
                        ),
                        "SalesItemLineDetail": {
                            "ItemRef": {"value": qbo_item_id},
                            "Qty": float(ctx["quantity"]),
                            "UnitPrice": float(ctx["unit_price"]),
                        },
                    }
                ],
                "PrivateNote": f"AquaFoods Order {order['id']} | Invoice {invoice_id}",
            }
            if customer_email and "@" in customer_email:
                qbo_payload["BillEmail"] = {"Address": customer_email}

            created_qbo_invoice: Optional[Dict[str, Any]] = None
            try:
                resp = execute_qbo_request(
                    connection=connection,
                    endpoint="invoice",
                    method="POST",
                    realm_id=active_realm_id,
                    json_data=qbo_payload,
                )
                created_qbo_invoice = resp.get("Invoice")
                if not created_qbo_invoice or not created_qbo_invoice.get("Id"):
                    raise RuntimeError("QuickBooks returned empty Invoice response.")
                creation_action = "created_new"
            except Exception as create_err:
                # Handle uncertain response / timeout / duplicate doc number cleanly
                logger.warning(
                    "QBO create invoice call raised error for %s (%s); checking QBO for existing DocNumber '%s'",
                    invoice_id,
                    create_err,
                    doc_number,
                )
                reconciled: Optional[Dict[str, Any]] = None
                try:
                    reconciled = _find_existing_qbo_invoice(
                        connection=connection,
                        doc_number=doc_number,
                        qbo_customer_id=qbo_customer_id,
                        realm_id=active_realm_id,
                    )
                except Exception as recon_err:
                    logger.error(
                        "Reconciliation lookup failed for %s: %s",
                        invoice_id,
                        recon_err,
                    )

                if reconciled is not None:
                    created_qbo_invoice = reconciled
                    creation_action = "reconciled_after_uncertain_response"
                else:
                    msg = f"QuickBooks invoice creation failed: {_sanitize_error(create_err)}"
                    _update_invoice_sync_error(
                        connection,
                        invoice_id=invoice_id,
                        sync_status="FAILED",
                        email_status=None,
                        error_message=msg,
                    )
                    raise InvoiceSyncError(msg, status_code=502, stage="create", retryable=True)

            _persist_created_invoice(
                connection,
                invoice_id=invoice_id,
                order_id=order["id"],
                qbo_invoice=created_qbo_invoice,
                realm_id=active_realm_id,
                fallback_doc_number=doc_number,
            )
            qbo_invoice_id = str(created_qbo_invoice["Id"]).strip()

    # Refresh local row after creation commit
    invoice_row = connection.execute("SELECT * FROM invoices WHERE id = %s", (invoice_id,)).fetchone()

    # 2. SEND INVOICE EMAIL VIA QUICKBOOKS (SEPARATE OPERATION)
    email_sent = invoice_row.get("qbo_email_status") == "SENT"
    if send_email and not email_sent:
        recipient_email = (customer.get("email") or "").strip()
        if not recipient_email or "@" not in recipient_email:
            msg = (
                f"Invoice {invoice_row['invoice_number']} was created in QuickBooks (ID: {qbo_invoice_id}), "
                f"but customer '{customer.get('name') or customer['id']}' has no valid email address."
            )
            _update_invoice_sync_error(
                connection,
                invoice_id=invoice_id,
                sync_status=None,  # Keep SYNCED
                email_status="FAILED",
                error_message=msg,
                recipient_email=recipient_email or None,
            )
            raise InvoiceSyncError(msg, status_code=400, stage="email", retryable=False)

        try:
            send_endpoint = f"invoice/{qbo_invoice_id}/send?sendTo={quote(recipient_email)}"
            send_resp = execute_qbo_request(
                connection=connection,
                endpoint=send_endpoint,
                method="POST",
                realm_id=active_realm_id,
                json_data=None,
                extra_headers={"Content-Type": "application/octet-stream"},
            )
            sent_inv = send_resp.get("Invoice")
            if not isinstance(sent_inv, dict) or not sent_inv.get("Id"):
                raise RuntimeError("QuickBooks invoice send response did not return an Invoice confirmation.")

            qbo_email_state = str(sent_inv.get("EmailStatus") or "").strip()
            if qbo_email_state and qbo_email_state.lower() not in ("emailsent", "sent"):
                raise RuntimeError(
                    f"QuickBooks did not confirm email delivery (EmailStatus='{qbo_email_state}')."
                )

            delivery_info = sent_inv.get("DeliveryInfo") or {}
            sent_at = _parse_qbo_datetime(delivery_info.get("DeliveryTime"))
            new_sync_token = str(sent_inv.get("SyncToken") or invoice_row.get("qbo_sync_token") or "0")
            now = datetime.now(timezone.utc)

            connection.execute(
                """
                UPDATE invoices
                SET qbo_email_status = 'SENT',
                    qbo_email_recipient = %s,
                    qbo_email_sent_at = %s,
                    qbo_sync_token = %s,
                    qbo_last_error = NULL,
                    updated_at = %s
                WHERE id = %s
                """,
                (recipient_email, sent_at, new_sync_token, now, invoice_id),
            )
            connection.commit()
            email_sent = True
        except Exception as email_err:
            msg = f"QuickBooks invoice email send failed: {_sanitize_error(email_err)}"
            _update_invoice_sync_error(
                connection,
                invoice_id=invoice_id,
                sync_status=None,  # Preserve SYNCED invoice creation state
                email_status="FAILED",
                error_message=msg,
                recipient_email=recipient_email,
            )
            raise InvoiceSyncError(msg, status_code=502, stage="email", retryable=True)

    return {
        "status": "synced",
        "action": creation_action,
        "invoice": get_invoice_by_id(connection, invoice_id),
        "qbo_invoice_id": qbo_invoice_id,
        "qbo_realm_id": active_realm_id,
        "email_sent": email_sent,
    }

