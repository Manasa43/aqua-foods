"""
Transactional shipment workflow service for AquaFoods.
Implements manual shipment creation (only for Approved orders, starting at 'Ordered'),
duplicate shipment prevention with row-level locking + DB constraint protection,
and strict 5-stage linear progression:
Ordered -> Packed -> In Transit -> Out for Delivery -> Delivered.
Never mutates orders.status.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import psycopg

from .order_workflow import WorkflowError, _to_decimal

SHIPMENT_STAGES: List[str] = [
    "Ordered",
    "Packed",
    "In Transit",
    "Out for Delivery",
    "Delivered",
]

# Legacy capitalization mapping used solely to interpret historical DB rows safely.
_LEGACY_STAGE_ALIASES: Dict[str, str] = {
    "ordered": "Ordered",
    "packed": "Packed",
    "in transit": "In Transit",
    "out for delivery": "Out for Delivery",
    "delivered": "Delivered",
}

_DEFAULT_MILESTONE_TITLES: Dict[str, str] = {
    "Ordered": "Shipment ordered",
    "Packed": "Packed at warehouse",
    "In Transit": "In Transit",
    "Out for Delivery": "Out for Delivery",
    "Delivered": "Delivered to customer",
}


def _parse_events(raw_events: Any) -> list:
    if isinstance(raw_events, list):
        return list(raw_events)
    if isinstance(raw_events, str):
        try:
            parsed = json.loads(raw_events)
            if isinstance(parsed, list):
                return parsed
        except (TypeError, ValueError):
            pass
    return []


def normalize_stage(stage: Optional[str]) -> Optional[str]:
    """Normalize legacy stage casing to canonical SHIPMENT_STAGES if recognized."""
    if stage is None:
        return None
    if stage in SHIPMENT_STAGES:
        return stage
    return _LEGACY_STAGE_ALIASES.get(str(stage).strip().lower())


def get_next_stage(current_status: Optional[str]) -> Optional[str]:
    """Return the single allowed next stage, or None if already Delivered."""
    canonical = normalize_stage(current_status)
    if canonical is None:
        return None
    idx = SHIPMENT_STAGES.index(canonical)
    if idx + 1 >= len(SHIPMENT_STAGES):
        return None
    return SHIPMENT_STAGES[idx + 1]


def _format_shipment_row(
    row: Dict[str, Any],
    order_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    created_at = row.get("created_at")
    updated_at = row.get("updated_at")
    qty = row.get("quantity")
    if qty is None and order_row is not None:
        qty = order_row.get("quantity")
    product = row.get("product")
    if product is None and order_row is not None:
        product = order_row.get("product")
    product_id = row.get("product_id")
    if product_id is None and order_row is not None:
        product_id = order_row.get("product_id")
    unit = row.get("unit")
    if unit is None and order_row is not None:
        unit = order_row.get("unit")

    return {
        "id": row["id"],
        "order_id": row.get("order_id"),
        "customer": row.get("customer"),
        "carrier": row.get("carrier"),
        "warehouse": row.get("warehouse"),
        "warehouse_id": row.get("warehouse_id"),
        "tracking_number": row.get("tracking_number"),
        "status": row.get("status"),
        "eta": row.get("eta"),
        "events": _parse_events(row.get("events")),
        "created_by": row.get("created_by"),
        "created_at": created_at.isoformat() if isinstance(created_at, datetime) else created_at,
        "updated_at": updated_at.isoformat() if isinstance(updated_at, datetime) else updated_at,
        "product": product,
        "product_id": product_id,
        "quantity": float(qty) if qty is not None else None,
        "dispatched_quantity": float(row.get("delivered_quantity") or 0.0),
        "delivered_quantity": float(row.get("delivered_quantity") or 0.0),
        "unit": unit,
    }


def _parse_optional_delivered_quantity(payload: Dict[str, Any]) -> Optional[Decimal]:
    """Parse optional dispatched_quantity or delivered_quantity as positive 2dp Decimal."""
    raw_val = None
    if payload.get("dispatched_quantity") is not None:
        raw_val = payload.get("dispatched_quantity")
    elif payload.get("delivered_quantity") is not None:
        raw_val = payload.get("delivered_quantity")

    if raw_val is None:
        return None
    raw = str(raw_val).strip()
    if not raw:
        return None
    try:
        dec = Decimal(raw).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise WorkflowError("Invalid dispatch/delivery quantity value.", 400) from exc
    if dec <= Decimal("0.00"):
        raise WorkflowError("Dispatched/delivered quantity must be greater than zero.", 400)
    return dec


def _fulfill_inventory_on_delivery(
    connection,
    shipment: Dict[str, Any],
    requested_delivered_qty: Optional[Decimal],
    finalize_delivery: bool,
    actor_id: str,
    now: datetime,
    fulfill_mode: str = "dispatch",
) -> Tuple[Decimal, Decimal]:
    """
    Atomically deduct dispatched/delivered quantity from On Hand stock (inventory.quantity)
    and release the corresponding reservation from inventory.reserved inside the active
    shipment transaction. Returns (new_fulfilled_total, fulfilled_in_this_step).
    """
    order_id = shipment.get("order_id")
    if not order_id:
        return Decimal("0.00"), Decimal("0.00")

    order = connection.execute(
        "SELECT * FROM orders WHERE id = %s FOR UPDATE",
        (order_id,),
    ).fetchone()
    if not order:
        raise WorkflowError(f"Parent order {order_id} not found for shipment {shipment['id']}.", 404)

    order_qty = _to_decimal(order.get("quantity"))
    prev_delivered = max(Decimal("0.00"), _to_decimal(shipment.get("delivered_quantity")))
    remaining_qty = max(
        Decimal("0.00"),
        (order_qty - prev_delivered).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )

    if requested_delivered_qty is not None:
        if requested_delivered_qty > remaining_qty:
            raise WorkflowError(
                f"Delivered quantity ({float(requested_delivered_qty):.2f}) exceeds remaining order quantity ({float(remaining_qty):.2f}).",
                400,
            )
        fulfill_qty = requested_delivered_qty
    else:
        fulfill_qty = remaining_qty

    if fulfill_qty <= Decimal("0.00"):
        return prev_delivered, Decimal("0.00")

    new_delivered_total = (prev_delivered + fulfill_qty).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    movements = connection.execute(
        "SELECT * FROM inventory_movements WHERE order_id = %s",
        (order_id,),
    ).fetchall()

    # Legacy compatibility: if order was already direct-deducted at approval time
    # and NOT subsequently reconciled into a reservation, do not deduct again
    has_unreconciled_approval_deduction = (
        any(m.get("movement_type") == "ORDER_APPROVAL_DEDUCTION" for m in movements)
        and not any(m.get("movement_type") == "ORDER_APPROVAL_RECONCILE_RESTORE" for m in movements)
    )
    if has_unreconciled_approval_deduction:
        return new_delivered_total, Decimal("0.00")

    warehouse_id = order.get("warehouse_id") or shipment.get("warehouse_id")
    product_id = order.get("product_id")
    unit = order.get("unit") or "kg"
    if not warehouse_id or not product_id:
        raise WorkflowError(
            f"Order {order_id} is missing warehouse_id or product_id mapping for stock deduction.",
            400,
        )

    idem_prefix = "SHIPMENT_DISPATCH" if fulfill_mode == "dispatch" else "SHIPMENT_DELIVERY"
    idem_key = f"{idem_prefix}:{shipment['id']}:{prev_delivered:.2f}:{new_delivered_total:.2f}"
    if any(m.get("idempotency_key") == idem_key for m in movements):
        raise WorkflowError(
            f"Duplicate stock deduction prevented for shipment {shipment['id']}.",
            400,
        )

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
        raise WorkflowError(
            f"Cannot complete delivery: no inventory record found for warehouse {warehouse_id} and product {product_id}.",
            400,
        )

    inv = inv_rows[0]
    qty_before = _to_decimal(inv.get("quantity"))
    reserved_before = max(Decimal("0.00"), _to_decimal(inv.get("reserved")))

    if qty_before < fulfill_qty:
        raise WorkflowError(
            f"Insufficient on-hand stock for delivery of {order.get('product') or product_id} "
            f"at {order.get('warehouse') or warehouse_id}: on hand {float(qty_before):.2f} {unit}, "
            f"delivery requires {float(fulfill_qty):.2f} {unit}.",
            400,
        )

    # Release fulfilled reservation; if finalized short-closed, release entire remaining reservation
    release_target = remaining_qty if finalize_delivery else fulfill_qty
    actual_release = min(reserved_before, release_target).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    qty_after = (qty_before - fulfill_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    reserved_after = max(
        Decimal("0.00"),
        (reserved_before - actual_release).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )

    connection.execute(
        """
        UPDATE inventory
        SET quantity = %s,
            reserved = %s
        WHERE id = %s
        """,
        (qty_after, reserved_after, inv["id"]),
    )

    is_partial_step = new_delivered_total < order_qty
    if fulfill_mode == "dispatch":
        movement_type = (
            "SHIPMENT_PARTIAL_DISPATCH_DEDUCTION"
            if is_partial_step
            else "SHIPMENT_DISPATCH_DEDUCTION"
        )
        action_verb = "dispatch"
    else:
        movement_type = (
            "SHIPMENT_PARTIAL_DELIVERY_DEDUCTION"
            if is_partial_step
            else "SHIPMENT_DELIVERY_DEDUCTION"
        )
        action_verb = "delivery"
    mov_id = f"MOV-{uuid4().hex[:12].upper()}"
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
            mov_id,
            inv["id"],
            warehouse_id,
            product_id,
            order_id,
            movement_type,
            -fulfill_qty,
            qty_before,
            qty_after,
            idem_key,
            actor_id,
            (
                f"Deducted {float(fulfill_qty):.2f} {unit} on {'partial ' if is_partial_step else ''}{action_verb} "
                f"of shipment {shipment['id']} (on_hand {float(qty_before):.2f} -> {float(qty_after):.2f}, "
                f"reserved {float(reserved_before):.2f} -> {float(reserved_after):.2f})"
            ),
            now,
        ),
    )

    # Record explicit audit movement if short-closed final delivery released leftover reserved qty
    short_close_extra = (actual_release - fulfill_qty).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if finalize_delivery and short_close_extra > Decimal("0.00"):
        short_mov_id = f"MOV-{uuid4().hex[:12].upper()}"
        short_idem_key = f"SHIPMENT_SHORT_CLOSE:{shipment['id']}"
        connection.execute(
            """
            INSERT INTO inventory_movements (
                id, inventory_id, warehouse_id, product_id, order_id,
                movement_type, quantity_delta, quantity_before, quantity_after,
                idempotency_key, performed_by, notes, created_at
            )
            VALUES (%s, %s, %s, %s, %s, 'SHIPMENT_SHORT_CLOSE_RELEASE', %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                short_mov_id,
                inv["id"],
                warehouse_id,
                product_id,
                order_id,
                -short_close_extra,
                max(Decimal("0.00"), reserved_before - fulfill_qty),
                reserved_after,
                short_idem_key,
                actor_id,
                f"Released unfulfilled remaining reservation ({float(short_close_extra):.2f} {unit}) on short-closed delivery {shipment['id']}",
                now,
            ),
        )

    return new_delivered_total, fulfill_qty


def create_shipment_transaction(
    connection,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Atomically create a manual shipment for an Approved order.
    - Locks parent order row (SELECT ... FOR UPDATE) to serialize concurrent attempts.
    - Rejects unapproved orders or orders that already have a shipment.
    - Always starts status at 'Ordered' and never alters orders.status.
    """
    order_id = str(payload.get("order_id", "")).strip()
    if not order_id:
        raise WorkflowError("Order ID is required", 400)

    if "status" in payload and payload.get("status") is not None:
        requested_status = str(payload.get("status")).strip()
        if requested_status and requested_status != "Ordered":
            raise WorkflowError(
                "New shipments must start with status 'Ordered'", 400
            )

    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%d %H:%M")
    year = now.strftime("%Y")
    created_by = actor_user["id"] if actor_user else None
    actor_name = actor_user.get("name", "Warehouse") if actor_user else "Warehouse"

    try:
        # 1. Lock parent order row so concurrent creation requests for the same order serialize cleanly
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

        if str(order.get("status") or "") != "Approved":
            raise WorkflowError(
                f"Only approved orders can be staged for shipment (current status: '{order.get('status')}')",
                400,
            )

        # 2. Check existing shipments for this order while holding the order lock
        existing = connection.execute(
            """
            SELECT id
            FROM shipments
            WHERE order_id = %s
            ORDER BY id ASC
            LIMIT 1
            """,
            (order_id,),
        ).fetchone()

        if existing is not None:
            raise WorkflowError(
                f"A shipment ({existing['id']}) has already been staged for Order {order_id}",
                400,
            )

        tracking_number = str(payload.get("tracking_number", "") or "").strip() or None
        carrier = str(payload.get("carrier", "") or "").strip() or None
        warehouse = (
            str(payload.get("warehouse", "") or "").strip()
            or order.get("warehouse")
            or None
        )
        warehouse_id = (
            str(payload.get("warehouse_id", "") or "").strip()
            or order.get("warehouse_id")
            or None
        )
        customer = order.get("customer") or ""
        eta = str(payload.get("eta", "") or "").strip() or None

        shipment_id = f"SHP-{year}-{uuid4().hex[:8].upper()}"
        initial_event = {
            "date": now_str,
            "title": "Shipment ordered",
            "location": warehouse or "Warehouse Depot",
            "by": actor_name,
            "stage": "Ordered",
        }

        row = connection.execute(
            """
            INSERT INTO shipments (
                id, eta, events, status, carrier, customer, order_id,
                warehouse, warehouse_id, tracking_number, created_by,
                created_at, updated_at
            )
            VALUES (
                %s, %s, %s, 'Ordered', %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s
            )
            RETURNING *
            """,
            (
                shipment_id,
                eta,
                json.dumps([initial_event], ensure_ascii=False),
                carrier,
                customer,
                order_id,
                warehouse,
                warehouse_id,
                tracking_number,
                created_by,
                now,
                now,
            ),
        ).fetchone()

        connection.commit()
    except psycopg.errors.UniqueViolation as exc:
        connection.rollback()
        raise WorkflowError(
            f"A shipment has already been staged for Order {order_id}", 400
        ) from exc
    except Exception:
        connection.rollback()
        raise

    return _format_shipment_row(row, order_row=order)


def update_shipment_transaction(
    connection,
    shipment_id: str,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
    advance_only: bool = False,
) -> Dict[str, Any]:
    """
    Atomically update a shipment or advance it by exactly one stage.
    Valid sequence: Ordered -> Packed -> In Transit -> Out for Delivery -> Delivered.
    Delivered shipments cannot be modified.
    Never modifies orders.status.
    """
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%d %H:%M")
    actor_id = actor_user["id"] if actor_user else "WAREHOUSE"
    actor_name = actor_user.get("name", "Warehouse") if actor_user else "Warehouse"

    try:
        shipment = connection.execute(
            """
            SELECT s.*, o.product, o.product_id, o.quantity, o.unit
            FROM shipments s
            LEFT JOIN orders o ON s.order_id = o.id
            WHERE s.id = %s
            FOR UPDATE OF s
            """,
            (shipment_id,),
        ).fetchone()

        if shipment is None:
            raise WorkflowError("Shipment not found", 404)

        raw_current_status = shipment.get("status")
        canonical_current = normalize_stage(raw_current_status)
        if canonical_current is None:
            raise WorkflowError(
                f"Shipment {shipment_id} has unrecognized current status '{raw_current_status}'",
                400,
            )

        if canonical_current == "Delivered":
            raise WorkflowError(
                "Delivered shipments are finalized and cannot be modified", 400
            )

        next_allowed = get_next_stage(canonical_current)
        target_status = raw_current_status
        status_changed = False

        if advance_only:
            if not next_allowed:
                raise WorkflowError(
                    "Delivered shipments are finalized and cannot be modified", 400
                )
            target_status = next_allowed
            status_changed = True
        elif "status" in payload and payload.get("status") is not None:
            requested_status = str(payload.get("status")).strip()
            if not requested_status:
                raise WorkflowError("Shipment status cannot be empty", 400)

            if requested_status != raw_current_status and requested_status != canonical_current:
                if requested_status not in SHIPMENT_STAGES:
                    raise WorkflowError(
                        f"Invalid shipment status '{requested_status}'. Must be one of: {', '.join(SHIPMENT_STAGES)}",
                        400,
                    )
                cur_idx = SHIPMENT_STAGES.index(canonical_current)
                req_idx = SHIPMENT_STAGES.index(requested_status)
                if req_idx < cur_idx:
                    raise WorkflowError(
                        f"Cannot move shipment backwards from '{canonical_current}' to '{requested_status}'",
                        400,
                    )
                if req_idx > cur_idx + 1:
                    raise WorkflowError(
                        f"Cannot skip shipment stages from '{canonical_current}' to '{requested_status}'. Next allowed stage is '{next_allowed}'.",
                        400,
                    )
                target_status = requested_status
                status_changed = True

        carrier = shipment.get("carrier")
        if "carrier" in payload:
            clean_carrier = str(payload.get("carrier") or "").strip()
            carrier = clean_carrier or None

        tracking_number = shipment.get("tracking_number")
        if "tracking_number" in payload:
            clean_trk = str(payload.get("tracking_number") or "").strip()
            tracking_number = clean_trk or None

        eta = shipment.get("eta")
        if "eta" in payload:
            clean_eta = str(payload.get("eta") or "").strip()
            eta = clean_eta or None

        events = _parse_events(shipment.get("events"))
        event_title = str(payload.get("event_title") or "").strip()
        event_location = str(payload.get("event_location") or "").strip()

        req_delivered_qty = _parse_optional_delivered_quantity(payload)
        is_partial_request = bool(payload.get("partial", False))
        is_finalize_request = bool(payload.get("finalize", False))
        is_dispatch_action = bool(payload.get("_dispatch_action", False))
        delivered_total = max(
            Decimal("0.00"), _to_decimal(shipment.get("delivered_quantity"))
        )
        fulfilled_now = Decimal("0.00")

        entering_dispatch = target_status == "In Transit" and canonical_current != "In Transit"
        should_fulfill = (
            entering_dispatch
            or target_status == "Delivered"
            or req_delivered_qty is not None
            or is_finalize_request
            or is_dispatch_action
        )
        if should_fulfill:
            if (
                req_delivered_qty is not None
                and not entering_dispatch
                and canonical_current not in {"In Transit", "Out for Delivery"}
                and target_status != "Delivered"
            ):
                raise WorkflowError(
                    f"Cannot dispatch or deliver stock while shipment is in '{canonical_current}' stage.",
                    400,
                )

            order_qty = _to_decimal(shipment.get("quantity"))
            remaining_qty = max(
                Decimal("0.00"),
                (order_qty - delivered_total).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                ),
            )
            is_dispatch_mode = is_dispatch_action or (
                entering_dispatch or (target_status == "In Transit" and canonical_current == "In Transit")
            )
            will_be_partial = (
                req_delivered_qty is not None
                and req_delivered_qty < remaining_qty
                and (is_partial_request or target_status != "Delivered")
                and not is_finalize_request
            )
            finalize_delivery = (
                (target_status == "Delivered" and not will_be_partial)
                or is_finalize_request
            )

            delivered_total, fulfilled_now = _fulfill_inventory_on_delivery(
                connection=connection,
                shipment=shipment,
                requested_delivered_qty=req_delivered_qty,
                finalize_delivery=finalize_delivery,
                actor_id=actor_id,
                now=now,
                fulfill_mode="dispatch" if is_dispatch_mode else "delivery",
            )

            if is_dispatch_mode and target_status != "Delivered":
                if entering_dispatch or canonical_current == "Packed":
                    target_status = "In Transit"
                else:
                    target_status = canonical_current
                status_changed = target_status != raw_current_status
                if not event_title and fulfilled_now > Decimal("0.00"):
                    unit = shipment.get("unit") or "kg"
                    if delivered_total < order_qty:
                        event_title = (
                            f"Partial dispatch confirmed ({float(fulfilled_now):.2f} {unit}; "
                            f"{float(delivered_total):.2f} / {float(order_qty):.2f} {unit} dispatched)"
                        )
                    else:
                        event_title = f"Dispatched from warehouse ({float(fulfilled_now):.2f} {unit})"
            elif will_be_partial:
                if canonical_current == "In Transit":
                    target_status = "Out for Delivery"
                else:
                    target_status = canonical_current
                status_changed = target_status != raw_current_status
                if not event_title:
                    unit = shipment.get("unit") or "kg"
                    event_title = (
                        f"Partial delivery confirmed ({float(fulfilled_now):.2f} {unit}; "
                        f"{float(delivered_total):.2f} / {float(order_qty):.2f} {unit} total)"
                    )
            else:
                target_status = "Delivered"
                status_changed = True

        if status_changed and not event_title:
            event_title = _DEFAULT_MILESTONE_TITLES.get(target_status, target_status)

        if event_title:
            default_location = (
                shipment.get("customer")
                if target_status == "Delivered"
                else shipment.get("warehouse")
            ) or "En route"
            events.insert(
                0,
                {
                    "date": now_str,
                    "title": event_title,
                    "location": event_location or default_location,
                    "by": actor_name,
                    "stage": target_status,
                },
            )

        updated = connection.execute(
            """
            UPDATE shipments
            SET status = %s,
                carrier = %s,
                tracking_number = %s,
                eta = %s,
                delivered_quantity = %s,
                events = %s,
                updated_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (
                target_status,
                carrier,
                tracking_number,
                eta,
                delivered_total,
                json.dumps(events, ensure_ascii=False),
                now,
                shipment_id,
            ),
        ).fetchone()

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return _format_shipment_row(updated, order_row=shipment)


def confirm_shipment_dispatch_transaction(
    connection,
    shipment_id: str,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Confirm full or partial warehouse dispatch for a shipment.
    - From 'Packed': moves shipment to 'In Transit' and deducts dispatched qty from On Hand
      while releasing the matching Reserved qty.
    - From 'In Transit' / 'Out for Delivery': dispatches additional remaining quantity
      (for partial dispatch batches) and rejects duplicate dispatch once full qty is fulfilled.
    """
    row = connection.execute(
        """
        SELECT s.id, s.status, s.delivered_quantity, o.quantity AS order_quantity
        FROM shipments s
        LEFT JOIN orders o ON s.order_id = o.id
        WHERE s.id = %s
        """,
        (shipment_id,),
    ).fetchone()
    if row is None:
        raise WorkflowError("Shipment not found", 404)

    canonical = normalize_stage(row.get("status"))
    if canonical == "Delivered":
        raise WorkflowError("Delivered shipments are finalized and cannot be dispatched again", 400)
    if canonical not in {"Packed", "In Transit", "Out for Delivery"}:
        raise WorkflowError(
            f"Shipment must be 'Packed' before dispatching (current stage: '{canonical}').",
            400,
        )

    order_qty = _to_decimal(row.get("order_quantity"))
    already_fulfilled = max(Decimal("0.00"), _to_decimal(row.get("delivered_quantity")))
    if order_qty > Decimal("0.00") and already_fulfilled >= order_qty:
        raise WorkflowError(
            f"Duplicate dispatch prevented: shipment {shipment_id} has already dispatched its full quantity.",
            400,
        )

    dispatch_payload = dict(payload or {})
    dispatch_payload["_dispatch_action"] = True
    if canonical == "Packed":
        dispatch_payload["status"] = "In Transit"
    else:
        dispatch_payload["status"] = canonical

    return update_shipment_transaction(
        connection,
        shipment_id,
        dispatch_payload,
        actor_user=actor_user,
    )


def confirm_shipment_delivery_transaction(
    connection,
    shipment_id: str,
    payload: Dict[str, Any],
    actor_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Confirm partial or full delivery for a dispatched shipment (In Transit or Out for Delivery).
    """
    shipment = connection.execute(
        "SELECT id, status FROM shipments WHERE id = %s",
        (shipment_id,),
    ).fetchone()
    if shipment is None:
        raise WorkflowError("Shipment not found", 404)

    canonical = normalize_stage(shipment.get("status"))
    if canonical == "Delivered":
        raise WorkflowError("Delivered shipments are finalized and cannot be modified", 400)
    if canonical not in {"In Transit", "Out for Delivery"}:
        raise WorkflowError(
            f"Shipment must be 'In Transit' or 'Out for Delivery' before confirming delivery (current stage: '{canonical}').",
            400,
        )

    delivery_payload = dict(payload or {})
    if "delivered_quantity" in delivery_payload and not delivery_payload.get("finalize"):
        delivery_payload.setdefault("partial", True)
        if canonical == "In Transit":
            delivery_payload["status"] = "Out for Delivery"
    else:
        if canonical == "In Transit":
            # Move to Out for Delivery first if advancing without delivered_quantity? Allow direct delivery confirmation when explicit /deliver endpoint is called
            delivery_payload["finalize"] = True
        delivery_payload["status"] = "Delivered" if canonical == "Out for Delivery" else canonical

    return update_shipment_transaction(
        connection,
        shipment_id,
        delivery_payload,
        actor_user=actor_user,
    )

