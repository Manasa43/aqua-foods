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
from typing import Any, Dict, List, Optional
from uuid import uuid4

import psycopg

from .order_workflow import WorkflowError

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
        "quantity": float(qty) if qty is not None else None,
        "unit": unit,
    }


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
    actor_name = actor_user.get("name", "Warehouse") if actor_user else "Warehouse"

    try:
        shipment = connection.execute(
            """
            SELECT s.*, o.product, o.quantity, o.unit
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

