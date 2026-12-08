"""
Transactional order and inventory workflow service for AquaFoods.
Implements targeted PostgreSQL operations with explicit row-level locks (SELECT ... FOR UPDATE),
atomic order approval (inventory deduction, movement audit, local invoice, QBO outbox job, notification),
non-reserving order creation and resubmission, and order rejection.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Optional, Tuple
from uuid import uuid4

from ..schemas.orders import OrderValidationError, parse_order_values

PENDING_ORDER_STATUSES = {"Pending", "Pending review"}


class WorkflowError(Exception):
    """Domain error with HTTP status code for order workflow operations."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _to_decimal(val: Any) -> Decimal:
    return Decimal(str(val if val is not None else 0)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _parse_history(raw_history: Any) -> list:
    if isinstance(raw_history, list):
        return list(raw_history)
    if isinstance(raw_history, str):
        try:
            parsed = json.loads(raw_history)
            if isinstance(parsed, list):
                return parsed
        except (TypeError, ValueError):
            pass
    return []


def _format_order_row(row: Dict[str, Any], stock_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    approved_at = row.get("approved_at")
    rejected_at = row.get("rejected_at")
    order_dict = {
        "id": row["id"],
        "date": row.get("date"),
        "unit": row.get("unit"),
        "price": float(row["price"]) if row.get("price") is not None else 0.0,
        "total": float(row["total"]) if row.get("total") is not None else 0.0,
        "status": row.get("status"),
        "product": row.get("product"),
        "customer": row.get("customer"),
        "quantity": float(row["quantity"]) if row.get("quantity") is not None else 0.0,
        "warehouse": row.get("warehouse"),
        "product_id": row.get("product_id"),
        "customer_id": row.get("customer_id"),
        "warehouse_id": row.get("warehouse_id"),
        "specification": row.get("specification"),
        "created_by": row.get("created_by"),
        "rejection_reason": row.get("rejection_reason"),
        "status_history": _parse_history(row.get("status_history")),
        "invoice_id": row.get("invoice_id"),
        "approved_by": row.get("approved_by"),
        "approved_at": approved_at.isoformat() if isinstance(approved_at, datetime) else approved_at,
        "rejected_by": row.get("rejected_by"),
        "rejected_at": rejected_at.isoformat() if isinstance(rejected_at, datetime) else rejected_at,
        "qbo_invoice_id": row.get("qbo_invoice_id"),
    }
    if stock_info is not None:
        order_dict["stock_info"] = stock_info
    return order_dict


def _check_informational_stock(
    connection,
    warehouse_id: str,
    product_id: str,
    requested_qty: Decimal,
    warehouse_name: str,
    product_name: str,
    unit: str,
) -> Dict[str, Any]:
    """
    Non-reserving, read-only stock check for order creation and resubmission.
    Never locks, reserves, or deducts inventory.
    """
    inv = connection.execute(
        """
        SELECT id, quantity, reserved
        FROM inventory
        WHERE warehouse_id = %s AND product_id = %s
        LIMIT 1
        """,
        (warehouse_id, product_id),
    ).fetchone()

    if not inv:
        available = Decimal("0.00")
    else:
        qty = _to_decimal(inv.get("quantity"))
        reserved = max(Decimal("0.00"), _to_decimal(inv.get("reserved")))
        available = max(Decimal("0.00"), qty - reserved)

    sufficient = available >= requested_qty
    warning = None
    if not sufficient:
        warning = (
            f"Informational stock notice: only {float(available):.2f} {unit} currently available "
            f"at {warehouse_name} for {product_name} (requested {float(requested_qty):.2f} {unit}). "
            "Order created as Pending; sufficient stock will be required at Admin approval."
        )

    return {
        "available_quantity": float(available),
        "requested_quantity": float(requested_qty),
        "sufficient_stock": sufficient,
        "warning": warning,
    }


def create_order_transaction(
    connection,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Create a new Pending order in PostgreSQL without reserving or deducting stock,
    and without creating an invoice, shipment, or QuickBooks job.
    """
    customer_id = str(payload.get("customer_id", "")).strip()
    product_id = str(payload.get("product_id", "")).strip()
    warehouse_id = str(payload.get("warehouse_id", "")).strip()

    customer = connection.execute(
        "SELECT id, name FROM customers WHERE id = %s", (customer_id,)
    ).fetchone()
    product = connection.execute(
        "SELECT id, name, unit, price, specification FROM products WHERE id = %s",
        (product_id,),
    ).fetchone()
    warehouse = connection.execute(
        "SELECT id, name FROM warehouses WHERE id = %s", (warehouse_id,)
    ).fetchone()

    if customer is None or product is None or warehouse is None:
        raise WorkflowError("A valid customer, product, and warehouse are required", 400)

    try:
        quantity_val, price_val = parse_order_values(
            payload, float(product.get("price") or 0)
        )
    except OrderValidationError as error:
        raise WorkflowError(str(error), 400) from error

    quantity_dec = _to_decimal(quantity_val)
    price_dec = _to_decimal(price_val)
    total_dec = (quantity_dec * price_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    unit = product.get("unit") or "kg"
    specification = (
        str(payload.get("specification", "")).strip()
        or product.get("specification")
        or ""
    )

    stock_info = _check_informational_stock(
        connection,
        warehouse["id"],
        product["id"],
        quantity_dec,
        warehouse["name"],
        product["name"],
        unit,
    )

    now = datetime.now(timezone.utc)
    now_date = now.date().isoformat()
    order_id = f"ORD-{uuid4().hex[:12].upper()}"
    created_by = actor_user["id"] if actor_user else None
    creator_name = (
        actor_user.get("name", "Salesperson") if actor_user else "Salesperson"
    )

    history = [
        {
            "status": "Pending",
            "date": now_date,
            "by": creator_name,
            "note": "Order submitted for review",
        }
    ]

    try:
        row = connection.execute(
            """
            INSERT INTO orders (
                id, date, unit, price, total, status, product, customer,
                quantity, warehouse, product_id, customer_id, warehouse_id,
                specification, created_by, rejection_reason, status_history,
                created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, 'Pending', %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, NULL, %s,
                %s, %s
            )
            RETURNING *
            """,
            (
                order_id,
                now_date,
                unit,
                price_dec,
                total_dec,
                product["name"],
                customer["name"],
                quantity_dec,
                warehouse["name"],
                product["id"],
                customer["id"],
                warehouse["id"],
                specification,
                created_by,
                json.dumps(history, ensure_ascii=False),
                now,
                now,
            ),
        ).fetchone()
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return _format_order_row(row, stock_info=stock_info)


def approve_order_transaction(
    connection,
    order_id: str,
    actor_user: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Atomically approve a Pending order:
    1. Lock order row (FOR UPDATE) and verify Pending status.
    2. Lock inventory row(s) deterministically (ORDER BY id ASC FOR UPDATE) and validate stock.
    3. Deduct inventory quantity once.
    4. Record inventory_movements entry with unique idempotency_key.
    5. Create one local invoice in invoices.
    6. Update order status to Approved with approved_by and approved_at and invoice_id.
    7. Enqueue one durable QuickBooks outbox job in quickbooks_outbox.
    8. Mark prior rejection notifications read and notify Salesperson of approval.
    9. Commit atomically (roll back entire transaction on any error).
    Returns (order_dict, invoice_dict).
    """
    admin_id = actor_user["id"] if actor_user else "SYSTEM"
    admin_name = (
        actor_user.get("name", "Administrator") if actor_user else "Administrator"
    )
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    try:
        # Step 1: Lock order row
        order = connection.execute(
            """
            SELECT *
            FROM orders
            WHERE id = %s
            FOR UPDATE
            """,
            (order_id,),
        ).fetchone()

        if order is None:
            raise WorkflowError("Order not found", 404)

        current_status = order.get("status") or ""
        if current_status not in PENDING_ORDER_STATUSES:
            raise WorkflowError(
                f"Order {order_id} cannot be approved because its current status is '{current_status}'. Only Pending orders can be approved.",
                400,
            )

        if order.get("invoice_id"):
            raise WorkflowError(
                f"Order {order_id} already has an associated invoice ({order['invoice_id']}).",
                400,
            )

        existing_reservation = connection.execute(
            """
            SELECT id
            FROM inventory_movements
            WHERE idempotency_key IN (%s, %s)
            LIMIT 1
            """,
            (f"ORDER_APPROVAL_RESERVATION:{order_id}", f"ORDER_APPROVAL:{order_id}"),
        ).fetchone()
        if existing_reservation:
            raise WorkflowError(
                f"Order {order_id} stock has already been reserved or deducted.",
                400,
            )

        warehouse_id = order.get("warehouse_id")
        product_id = order.get("product_id")
        ordered_qty = _to_decimal(order.get("quantity"))

        if not warehouse_id or not product_id or ordered_qty <= Decimal("0.00"):
            raise WorkflowError(
                "Order is missing valid warehouse, product, or positive quantity.", 400
            )

        # Step 2: Deterministic row lock on inventory
        inv_rows = connection.execute(
            """
            SELECT *
            FROM inventory
            WHERE warehouse_id = %s AND product_id = %s
            ORDER BY id ASC
            FOR UPDATE
            """,
            (warehouse_id, product_id),
        ).fetchall()

        if not inv_rows:
            unit = order.get("unit") or "kg"
            raise WorkflowError(
                f"Insufficient available stock at {order.get('warehouse') or warehouse_id} "
                f"for {order.get('product') or product_id}: "
                f"available 0.00 {unit}, requested {float(ordered_qty):.2f} {unit}.",
                400,
            )

        inv = inv_rows[0]
        unit = order.get("unit") or inv.get("unit") or "kg"
        qty_before = _to_decimal(inv.get("quantity"))
        reserved_before = max(Decimal("0.00"), _to_decimal(inv.get("reserved")))
        available_before = max(Decimal("0.00"), qty_before - reserved_before)

        if available_before < ordered_qty:
            raise WorkflowError(
                f"Insufficient available stock at {order.get('warehouse') or warehouse_id} "
                f"for {order.get('product') or product_id}: "
                f"available {float(available_before):.2f} {unit}, requested {float(ordered_qty):.2f} {unit}.",
                400,
            )

        # Step 3: Reserve ordered quantity (do NOT deduct On Hand stock until dispatch/delivery)
        reserved_after = (reserved_before + ordered_qty).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        available_after = max(Decimal("0.00"), qty_before - reserved_after)
        connection.execute(
            """
            UPDATE inventory
            SET reserved = %s
            WHERE id = %s
            """,
            (reserved_after, inv["id"]),
        )

        # Step 4: Insert inventory movement with idempotency key
        movement_id = f"MOV-{uuid4().hex[:12].upper()}"
        movement_idem_key = f"ORDER_APPROVAL_RESERVATION:{order_id}"
        connection.execute(
            """
            INSERT INTO inventory_movements (
                id, inventory_id, warehouse_id, product_id, order_id,
                movement_type, quantity_delta, quantity_before, quantity_after,
                idempotency_key, performed_by, notes, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                movement_id,
                inv["id"],
                warehouse_id,
                product_id,
                order_id,
                "ORDER_APPROVAL_RESERVATION",
                ordered_qty,
                reserved_before,
                reserved_after,
                movement_idem_key,
                admin_id,
                (
                    f"Reserved {float(ordered_qty):.2f} {unit} upon admin approval of order {order_id} "
                    f"(on_hand {float(qty_before):.2f}, reserved {float(reserved_before):.2f} -> {float(reserved_after):.2f}, "
                    f"available {float(available_before):.2f} -> {float(available_after):.2f})"
                ),
                now,
            ),
        )

        # Step 5: Create one local invoice
        account = connection.execute(
            "SELECT id FROM accounts WHERE customer_id = %s LIMIT 1",
            (order["customer_id"],),
        ).fetchone()
        account_id = account["id"] if account else None

        unit_price = _to_decimal(order.get("price"))
        total_amount = _to_decimal(order.get("total"))
        if total_amount <= Decimal("0.00"):
            total_amount = (ordered_qty * unit_price).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        invoice_id = f"INV-{uuid4().hex[:12].upper()}"
        invoice_number = f"AF-{now.strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"

        invoice_row = connection.execute(
            """
            INSERT INTO invoices (
                id, invoice_number, order_id, customer_id, account_id,
                product_id, quantity, unit_price, total_amount, paid_amount,
                balance_due, currency, status, qbo_sync_status, qbo_email_status,
                issued_at, created_by, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, 0.00,
                %s, 'USD', 'OPEN', 'PENDING', 'NOT_SENT',
                %s, %s, %s, %s
            )
            RETURNING *
            """,
            (
                invoice_id,
                invoice_number,
                order_id,
                order["customer_id"],
                account_id,
                product_id,
                ordered_qty,
                unit_price,
                total_amount,
                total_amount,
                now,
                admin_id,
                now,
                now,
            ),
        ).fetchone()

        # Step 6: Update order status to Approved
        history = _parse_history(order.get("status_history"))
        history.append(
            {
                "status": "Approved",
                "date": now_iso,
                "by": admin_name,
                "note": f"Order approved for fulfillment (Invoice {invoice_number})",
            }
        )

        updated_order = connection.execute(
            """
            UPDATE orders
            SET status = 'Approved',
                approved_by = %s,
                approved_at = %s,
                invoice_id = %s,
                status_history = %s,
                updated_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (
                admin_id,
                now,
                invoice_id,
                json.dumps(history, ensure_ascii=False),
                now,
                order_id,
            ),
        ).fetchone()

        # Step 7: Insert one durable QuickBooks outbox job
        outbox_id = f"OBX-{uuid4().hex[:12].upper()}"
        outbox_idem_key = f"QBO_INVOICE_SYNC:{invoice_id}"
        outbox_payload = json.dumps(
            {
                "invoice_id": invoice_id,
                "invoice_number": invoice_number,
                "order_id": order_id,
                "customer_id": order["customer_id"],
                "product_id": product_id,
                "quantity": float(ordered_qty),
                "unit_price": float(unit_price),
                "total_amount": float(total_amount),
            },
            ensure_ascii=False,
        )
        connection.execute(
            """
            INSERT INTO quickbooks_outbox (
                id, job_type, entity_type, entity_id, idempotency_key,
                payload, status, attempts, max_attempts, next_attempt_at,
                created_at, updated_at
            )
            VALUES (%s, 'CREATE_AND_SEND_INVOICE', 'INVOICE', %s, %s, %s, 'PENDING', 0, 5, %s, %s, %s)
            """,
            (
                outbox_id,
                invoice_id,
                outbox_idem_key,
                outbox_payload,
                now,
                now,
                now,
            ),
        )

        # Step 8: Mark prior rejection notifications read & notify salesperson of approval
        connection.execute(
            "UPDATE notifications SET is_read = TRUE WHERE order_id = %s",
            (order_id,),
        )
        creator_id = order.get("created_by")
        if creator_id:
            notif_id = f"NTF-{uuid4().hex[:10].upper()}"
            connection.execute(
                """
                INSERT INTO notifications (id, user_id, order_id, title, message, type, is_read, created_at)
                VALUES (%s, %s, %s, %s, %s, 'ORDER_APPROVED', FALSE, %s)
                """,
                (
                    notif_id,
                    creator_id,
                    order_id,
                    f"Order {order_id} Approved",
                    f"Order {order_id} was approved by {admin_name}. Invoice {invoice_number} created.",
                    now_iso,
                ),
            )

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    invoice_dict = {
        "id": invoice_row["id"],
        "invoice_number": invoice_row["invoice_number"],
        "order_id": invoice_row["order_id"],
        "customer_id": invoice_row["customer_id"],
        "account_id": invoice_row.get("account_id"),
        "product_id": invoice_row["product_id"],
        "quantity": float(invoice_row["quantity"]),
        "unit_price": float(invoice_row["unit_price"]),
        "total_amount": float(invoice_row["total_amount"]),
        "paid_amount": float(invoice_row["paid_amount"]),
        "balance_due": float(invoice_row["balance_due"]),
        "status": invoice_row["status"],
        "qbo_sync_status": invoice_row["qbo_sync_status"],
        "qbo_email_status": invoice_row["qbo_email_status"],
    }
    return _format_order_row(updated_order), invoice_dict


def reject_order_transaction(
    connection,
    order_id: str,
    reason: str,
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Atomically reject a Pending order without touching inventory,
    record rejected_by/rejected_at/rejection_reason, and notify Salesperson.
    """
    clean_reason = (reason or "").strip() or "Administrative review rejection"
    admin_id = actor_user["id"] if actor_user else "SYSTEM"
    admin_name = (
        actor_user.get("name", "Administrator") if actor_user else "Administrator"
    )
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    try:
        order = connection.execute(
            """
            SELECT *
            FROM orders
            WHERE id = %s
            FOR UPDATE
            """,
            (order_id,),
        ).fetchone()

        if order is None:
            raise WorkflowError("Order not found", 404)

        current_status = order.get("status") or ""
        if current_status not in PENDING_ORDER_STATUSES:
            raise WorkflowError(
                f"Order {order_id} cannot be rejected because its current status is '{current_status}'. Only Pending orders can be rejected.",
                400,
            )

        history = _parse_history(order.get("status_history"))
        history.append(
            {
                "status": "Rejected",
                "date": now_iso,
                "reason": clean_reason,
                "by": admin_name,
                "note": f"Order rejected: {clean_reason}",
            }
        )

        updated_order = connection.execute(
            """
            UPDATE orders
            SET status = 'Rejected',
                rejection_reason = %s,
                rejected_by = %s,
                rejected_at = %s,
                status_history = %s,
                updated_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (
                clean_reason,
                admin_id,
                now,
                json.dumps(history, ensure_ascii=False),
                now,
                order_id,
            ),
        ).fetchone()

        creator_id = order.get("created_by")
        if creator_id:
            notif_id = f"NTF-{uuid4().hex[:10].upper()}"
            connection.execute(
                """
                INSERT INTO notifications (id, user_id, order_id, title, message, type, is_read, created_at)
                VALUES (%s, %s, %s, %s, %s, 'ORDER_REJECTED', FALSE, %s)
                """,
                (
                    notif_id,
                    creator_id,
                    order_id,
                    f"Order {order_id} Rejected",
                    clean_reason,
                    now_iso,
                ),
            )

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return _format_order_row(updated_order)


def resubmit_order_transaction(
    connection,
    order_id: str,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Resubmit a Rejected order back to Pending status without reserving or deducting stock.
    """
    user_name = (
        actor_user.get("name", "Salesperson") if actor_user else "Salesperson"
    )
    now = datetime.now(timezone.utc)
    now_date = now.date().isoformat()

    try:
        order = connection.execute(
            """
            SELECT *
            FROM orders
            WHERE id = %s
            FOR UPDATE
            """,
            (order_id,),
        ).fetchone()

        if order is None:
            raise WorkflowError("Order not found", 404)

        if str(order.get("status") or "").lower() != "rejected":
            raise WorkflowError("Only rejected orders can be resubmitted for review", 400)

        warehouse_id = str(
            payload.get("warehouse_id") or order.get("warehouse_id") or ""
        ).strip()
        warehouse = connection.execute(
            "SELECT id, name FROM warehouses WHERE id = %s", (warehouse_id,)
        ).fetchone()
        if not warehouse:
            raise WorkflowError("A valid warehouse is required", 400)

        product = connection.execute(
            "SELECT id, name, unit, price FROM products WHERE id = %s",
            (order.get("product_id"),),
        ).fetchone()
        if not product:
            raise WorkflowError("Product associated with order not found", 400)

        try:
            quantity_val, price_val = parse_order_values(
                {
                    "quantity": payload.get("quantity", order.get("quantity")),
                    "price": payload.get("price", order.get("price")),
                },
                float(product.get("price") or 0),
            )
        except OrderValidationError as error:
            raise WorkflowError(str(error), 400) from error

        quantity_dec = _to_decimal(quantity_val)
        price_dec = _to_decimal(price_val)
        total_dec = (quantity_dec * price_dec).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        spec_val = order.get("specification") or ""
        if "specification" in payload and str(payload.get("specification", "")).strip():
            spec_val = str(payload.get("specification", "")).strip()

        stock_info = _check_informational_stock(
            connection,
            warehouse["id"],
            product["id"],
            quantity_dec,
            warehouse["name"],
            product["name"],
            order.get("unit") or product.get("unit") or "kg",
        )

        prev_reason = order.get("rejection_reason")
        history = _parse_history(order.get("status_history"))
        history.append(
            {
                "status": "Pending",
                "date": now_date,
                "by": user_name,
                "note": f'Order corrected and resubmitted for review. Previous rejection reason: {prev_reason or "N/A"}',
            }
        )

        updated_order = connection.execute(
            """
            UPDATE orders
            SET quantity = %s,
                price = %s,
                total = %s,
                warehouse_id = %s,
                warehouse = %s,
                specification = %s,
                status = 'Pending',
                status_history = %s,
                updated_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (
                quantity_dec,
                price_dec,
                total_dec,
                warehouse["id"],
                warehouse["name"],
                spec_val,
                json.dumps(history, ensure_ascii=False),
                now,
                order_id,
            ),
        ).fetchone()

        connection.execute(
            "UPDATE notifications SET is_read = TRUE WHERE order_id = %s",
            (order_id,),
        )

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return _format_order_row(updated_order, stock_info=stock_info)


def delete_order_transaction(
    connection,
    order_id: str,
    reason: Optional[str] = None,
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Safely delete or cancel an order depending on its lifecycle state and linked records.
    - RBAC: ADMIN can delete/cancel orders. SALES_PERSON can only delete their own unapproved orders. WAREHOUSE is forbidden.
    - Data safety:
      - If recorded payments exist on linked invoices: REJECT (cannot delete/cancel).
      - If active shipments (in-transit/delivered) exist: REJECT.
      - If linked invoices or inventory movements exist: SOFT-DELETE (Cancel order, restore deducted inventory, void invoice, cancel pending QBO outbox jobs, cancel shipments, record status_history).
      - If unapproved with no financial/inventory records: PERMANENT DELETE (remove notifications, attachments, and order row).
    """
    actor_role = (actor_user.get("role") or "").upper() if actor_user else "ADMIN"
    actor_id = actor_user.get("id") if actor_user else "SYSTEM"
    actor_name = actor_user.get("name", "Administrator") if actor_user else "Administrator"

    if actor_role not in {"ADMIN", "SALES_PERSON"}:
        raise WorkflowError(
            "Unauthorized: Only Administrators and Salespersons can delete or cancel orders",
            403,
        )

    try:
        order = connection.execute(
            """
            SELECT *
            FROM orders
            WHERE id = %s
            FOR UPDATE
            """,
            (order_id,),
        ).fetchone()

        if order is None:
            raise WorkflowError("Order not found", 404)

        order_status = str(order.get("status") or "")
        if order_status.lower() == "cancelled":
            raise WorkflowError(f"Order {order_id} is already cancelled.", 400)

        if actor_role == "SALES_PERSON":
            creator = order.get("created_by")
            if creator and creator != actor_id:
                raise WorkflowError(
                    "Salespersons can only delete orders they created", 403
                )
            if order_status not in {"Pending", "Pending review", "Rejected", "Draft"}:
                raise WorkflowError(
                    "Salespersons can only delete unapproved orders. Approved orders require Administrator cancellation.",
                    403,
                )

        # 1. Check linked invoices and payment status
        invoice_rows = connection.execute(
            """
            SELECT id, invoice_number, paid_amount, total_amount, status, qbo_invoice_id
            FROM invoices
            WHERE order_id = %s
            """,
            (order_id,),
        ).fetchall()

        has_paid_amount = any(
            Decimal(str(r.get("paid_amount") or 0)) > Decimal("0.00")
            for r in invoice_rows
        )
        if has_paid_amount:
            raise WorkflowError(
                f"Cannot delete or cancel order {order_id}: payments have already been collected against invoice. Financial records cannot be removed.",
                400,
            )

        invoice_ids = [r["id"] for r in invoice_rows]
        if invoice_ids:
            payment_exists = connection.execute(
                """
                SELECT 1 FROM payments
                WHERE invoice_id = ANY(%s) AND is_voided = FALSE AND is_deleted = FALSE
                LIMIT 1
                """,
                (invoice_ids,),
            ).fetchone()
            if payment_exists:
                raise WorkflowError(
                    f"Cannot delete or cancel order {order_id}: linked payment records exist. Financial records cannot be removed.",
                    400,
                )

            alloc_exists = connection.execute(
                """
                SELECT 1 FROM payment_allocations
                WHERE invoice_id = ANY(%s)
                LIMIT 1
                """,
                (invoice_ids,),
            ).fetchone()
            if alloc_exists:
                raise WorkflowError(
                    f"Cannot delete or cancel order {order_id}: payment allocations exist for this order's invoice.",
                    400,
                )

        # 2. Check linked shipments
        shipments = connection.execute(
            "SELECT id, status FROM shipments WHERE order_id = %s",
            (order_id,),
        ).fetchall()
        for shp in shipments:
            shp_status = str(shp.get("status") or "").lower()
            if shp_status in {
                "delivered",
                "in-transit",
                "in transit",
                "out-for-delivery",
                "out for delivery",
                "completed",
            }:
                raise WorkflowError(
                    f"Cannot delete or cancel order {order_id}: linked shipment {shp.get('id')} is {shp.get('status')}.",
                    400,
                )

        # 3. Check inventory movements
        movements = connection.execute(
            "SELECT * FROM inventory_movements WHERE order_id = %s",
            (order_id,),
        ).fetchall()

        needs_soft_delete = (
            len(invoice_rows) > 0
            or len(movements) > 0
            or order_status in {"Approved", "In Fulfillment", "Shipped"}
        )

        clean_reason = (reason or "").strip() or (
            "Cancelled by administrator" if needs_soft_delete else "Deleted by user"
        )
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        if needs_soft_delete:
            if actor_role != "ADMIN":
                raise WorkflowError(
                    "Only Administrators can cancel orders with linked invoices or inventory movements.",
                    403,
                )

            # 1) Release reserved stock for reservation-based approvals (without changing On Hand stock)
            already_released = any(
                m.get("movement_type") == "ORDER_CANCELLATION_RELEASE"
                for m in movements
            )
            reservation_movements = [
                m
                for m in movements
                if m.get("movement_type") == "ORDER_APPROVAL_RESERVATION"
            ]
            if reservation_movements and not already_released:
                fulfilled_released = sum(
                    (
                        abs(Decimal(str(m.get("quantity_delta") or 0)))
                        for m in movements
                        if m.get("movement_type")
                        in {
                            "SHIPMENT_DISPATCH_DEDUCTION",
                            "SHIPMENT_PARTIAL_DISPATCH_DEDUCTION",
                            "SHIPMENT_DELIVERY_DEDUCTION",
                            "SHIPMENT_PARTIAL_DELIVERY_DEDUCTION",
                            "SHIPMENT_SHORT_CLOSE_RELEASE",
                        }
                    ),
                    Decimal("0.00"),
                )
                remaining_to_release_total = max(
                    Decimal("0.00"),
                    sum(
                        (
                            abs(Decimal(str(m.get("quantity_delta") or 0)))
                            for m in reservation_movements
                        ),
                        Decimal("0.00"),
                    )
                    - fulfilled_released,
                )
                if remaining_to_release_total > Decimal("0.00"):
                    target_inv_id = reservation_movements[0].get("inventory_id")
                    if target_inv_id:
                        inv = connection.execute(
                            "SELECT id, quantity, reserved FROM inventory WHERE id = %s FOR UPDATE",
                            (target_inv_id,),
                        ).fetchone()
                        if inv:
                            reserved_before = max(
                                Decimal("0.00"), Decimal(str(inv.get("reserved") or 0))
                            )
                            release_qty = min(reserved_before, remaining_to_release_total).quantize(
                                Decimal("0.01"), rounding=ROUND_HALF_UP
                            )
                            if release_qty > Decimal("0.00"):
                                reserved_after = max(
                                    Decimal("0.00"),
                                    (reserved_before - release_qty).quantize(
                                        Decimal("0.01"), rounding=ROUND_HALF_UP
                                    ),
                                )
                                connection.execute(
                                    "UPDATE inventory SET reserved = %s WHERE id = %s",
                                    (reserved_after, target_inv_id),
                                )
                                release_mov_id = f"MOV-{uuid4().hex[:12].upper()}"
                                release_key = f"ORDER_CANCEL_RELEASE:{order_id}"
                                connection.execute(
                                    """
                                    INSERT INTO inventory_movements (
                                        id, inventory_id, warehouse_id, product_id, order_id,
                                        movement_type, quantity_delta, quantity_before, quantity_after,
                                        idempotency_key, performed_by, notes, created_at
                                    )
                                    VALUES (%s, %s, %s, %s, %s, 'ORDER_CANCELLATION_RELEASE', %s, %s, %s, %s, %s, %s, %s)
                                    """,
                                    (
                                        release_mov_id,
                                        target_inv_id,
                                        reservation_movements[0].get("warehouse_id"),
                                        reservation_movements[0].get("product_id"),
                                        order_id,
                                        -release_qty,
                                        reserved_before,
                                        reserved_after,
                                        release_key,
                                        actor_id,
                                        f"Released reserved stock ({float(release_qty):.2f}) upon order cancellation for {order_id}",
                                        now,
                                    ),
                                )

            # 2) Legacy safeguard: revert direct on-hand deductions only if not already restored or reconciled
            already_restored = any(
                m.get("movement_type")
                in {"ORDER_CANCELLATION_RESTORE", "ORDER_APPROVAL_RECONCILE_RESTORE"}
                for m in movements
            )
            approval_movements = (
                []
                if already_restored
                else [
                    m
                    for m in movements
                    if m.get("movement_type") == "ORDER_APPROVAL_DEDUCTION"
                ]
            )
            for m in approval_movements:
                inv_id = m.get("inventory_id")
                qty_delta = abs(Decimal(str(m.get("quantity_delta") or 0)))
                if qty_delta > Decimal("0.00") and inv_id:
                    inv = connection.execute(
                        "SELECT id, quantity FROM inventory WHERE id = %s FOR UPDATE",
                        (inv_id,),
                    ).fetchone()
                    if inv:
                        current_qty = Decimal(str(inv.get("quantity") or 0))
                        new_qty = current_qty + qty_delta
                        connection.execute(
                            "UPDATE inventory SET quantity = %s WHERE id = %s",
                            (new_qty, inv_id),
                        )
                        restore_mov_id = f"MOV-{uuid4().hex[:12].upper()}"
                        restore_key = f"ORDER_CANCEL_RESTORE:{order_id}:{restore_mov_id}"
                        connection.execute(
                            """
                            INSERT INTO inventory_movements (
                                id, inventory_id, warehouse_id, product_id, order_id,
                                movement_type, quantity_delta, quantity_before, quantity_after,
                                idempotency_key, performed_by, notes, created_at
                            )
                            VALUES (%s, %s, %s, %s, %s, 'ORDER_CANCELLATION_RESTORE', %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                restore_mov_id,
                                inv_id,
                                m.get("warehouse_id"),
                                m.get("product_id"),
                                order_id,
                                qty_delta,
                                current_qty,
                                new_qty,
                                restore_key,
                                actor_id,
                                f"Stock restored upon order cancellation for {order_id}",
                                now,
                            ),
                        )

            # Void invoices
            connection.execute(
                "UPDATE invoices SET status = 'VOIDED', updated_at = %s WHERE order_id = %s",
                (now, order_id),
            )

            # Cancel pending QuickBooks outbox sync jobs
            for inv in invoice_rows:
                connection.execute(
                    """
                    UPDATE quickbooks_outbox
                    SET status = 'CANCELLED', updated_at = %s
                    WHERE entity_type = 'INVOICE' AND entity_id = %s AND status = 'PENDING'
                    """,
                    (now, inv["id"]),
                )

            # Cancel draft/pending shipments
            connection.execute(
                "UPDATE shipments SET status = 'Cancelled', updated_at = %s WHERE order_id = %s",
                (now, order_id),
            )

            # Append audit history to order status_history
            history = _parse_history(order.get("status_history"))
            history.append(
                {
                    "status": "Cancelled",
                    "date": now_iso,
                    "reason": clean_reason,
                    "by": actor_name,
                    "note": f"Order cancelled: {clean_reason}",
                }
            )

            updated_order = connection.execute(
                """
                UPDATE orders
                SET status = 'Cancelled',
                    status_history = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING *
                """,
                (
                    json.dumps(history, ensure_ascii=False),
                    now,
                    order_id,
                ),
            ).fetchone()

            # Notify creator if salesperson
            creator_id = order.get("created_by")
            if creator_id and creator_id != actor_id:
                notif_id = f"NTF-{uuid4().hex[:10].upper()}"
                connection.execute(
                    """
                    INSERT INTO notifications (id, user_id, order_id, title, message, type, is_read, created_at)
                    VALUES (%s, %s, %s, %s, %s, 'ORDER_CANCELLED', FALSE, %s)
                    """,
                    (
                        notif_id,
                        creator_id,
                        order_id,
                        f"Order {order_id} Cancelled",
                        f"Order {order_id} was cancelled by {actor_name}. Reason: {clean_reason}",
                        now_iso,
                    ),
                )

            connection.commit()
            result = _format_order_row(updated_order)
            result["action"] = "cancelled"
            result["deleted"] = False
            result["message"] = (
                f"Order {order_id} has been cancelled. Inventory restored and invoices voided."
            )
            return result

        else:
            # Permanent deletion for eligible unapproved orders with no financial/inventory records
            connection.execute(
                "DELETE FROM notifications WHERE order_id = %s", (order_id,)
            )
            connection.execute(
                "DELETE FROM attachments WHERE order_id = %s", (order_id,)
            )
            connection.execute("DELETE FROM orders WHERE id = %s", (order_id,))
            connection.commit()
            return {
                "id": order_id,
                "action": "deleted",
                "deleted": True,
                "message": f"Order {order_id} was permanently deleted.",
            }

    except Exception:
        connection.rollback()
        raise


