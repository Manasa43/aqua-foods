-- Migration 008: Reconcile legacy ORDER_APPROVAL_DEDUCTION movements into
-- Reserve-on-Approval / Deduct-on-Dispatch inventory balances without double-deducting.

DO $$
DECLARE
    rec RECORD;
    v_has_dispatched_shipment BOOLEAN;
    v_inv RECORD;
    v_qty_before NUMERIC(14, 2);
    v_qty_after NUMERIC(14, 2);
    v_res_before NUMERIC(14, 2);
    v_res_after NUMERIC(14, 2);
    v_mov_reconcile_id TEXT;
    v_mov_reserve_id TEXT;
BEGIN
    FOR rec IN
        SELECT
            m.id AS movement_id,
            m.inventory_id,
            m.warehouse_id,
            m.product_id,
            m.order_id,
            ABS(COALESCE(m.quantity_delta, 0))::NUMERIC(14, 2) AS qty,
            o.status AS order_status,
            o.quantity AS order_qty
        FROM inventory_movements m
        LEFT JOIN orders o ON o.id = m.order_id
        WHERE m.movement_type = 'ORDER_APPROVAL_DEDUCTION'
          AND m.order_id IS NOT NULL
          AND m.inventory_id IS NOT NULL
          AND ABS(COALESCE(m.quantity_delta, 0)) > 0
          AND NOT EXISTS (
              SELECT 1
              FROM inventory_movements m2
              WHERE m2.order_id = m.order_id
                AND m2.movement_type IN (
                    'ORDER_CANCELLATION_RESTORE',
                    'ORDER_APPROVAL_RECONCILE_RESTORE',
                    'ORDER_APPROVAL_RESERVATION',
                    'SHIPMENT_DISPATCH_DEDUCTION',
                    'SHIPMENT_PARTIAL_DISPATCH_DEDUCTION',
                    'SHIPMENT_DELIVERY_DEDUCTION',
                    'SHIPMENT_PARTIAL_DELIVERY_DEDUCTION'
                )
          )
        ORDER BY m.created_at ASC, m.id ASC
    LOOP
        IF LOWER(COALESCE(rec.order_status, '')) IN ('cancelled', 'rejected') THEN
            SELECT id, quantity
            INTO v_inv
            FROM inventory
            WHERE id = rec.inventory_id
            FOR UPDATE;

            IF FOUND THEN
                v_qty_before := COALESCE(v_inv.quantity, 0)::NUMERIC(14, 2);
                v_qty_after := ROUND(v_qty_before + rec.qty, 2);

                UPDATE inventory
                SET quantity = v_qty_after
                WHERE id = rec.inventory_id;

                v_mov_reconcile_id := 'MOV-' || UPPER(SUBSTRING(MD5('CANCEL-RESTORE-' || rec.order_id || '-' || rec.movement_id), 1, 12));
                INSERT INTO inventory_movements (
                    id, inventory_id, warehouse_id, product_id, order_id,
                    movement_type, quantity_delta, quantity_before, quantity_after,
                    idempotency_key, performed_by, notes, created_at
                )
                VALUES (
                    v_mov_reconcile_id,
                    rec.inventory_id,
                    rec.warehouse_id,
                    rec.product_id,
                    rec.order_id,
                    'ORDER_CANCELLATION_RESTORE',
                    rec.qty,
                    v_qty_before,
                    v_qty_after,
                    'ORDER_CANCEL_RESTORE:' || rec.order_id || ':' || v_mov_reconcile_id,
                    'SYSTEM_MIGRATION_008',
                    'Reconciled legacy approval deduction for cancelled/rejected order ' || rec.order_id,
                    NOW()
                )
                ON CONFLICT (idempotency_key) DO NOTHING;
            END IF;
            CONTINUE;
        END IF;

        SELECT EXISTS (
            SELECT 1
            FROM shipments s
            WHERE s.order_id = rec.order_id
              AND LOWER(COALESCE(s.status, '')) IN (
                  'in transit',
                  'in-transit',
                  'out for delivery',
                  'out-for-delivery',
                  'delivered',
                  'completed'
              )
        )
        INTO v_has_dispatched_shipment;

        IF v_has_dispatched_shipment THEN
            -- Order already left the warehouse under legacy flow where On Hand was deducted at approval.
            -- Sync delivered_quantity so future stage transitions (Out for Delivery / Delivered) do not double-deduct.
            UPDATE shipments
            SET delivered_quantity = GREATEST(
                    COALESCE(delivered_quantity, 0),
                    LEAST(COALESCE(rec.order_qty, rec.qty), rec.qty)
                )
            WHERE order_id = rec.order_id
              AND LOWER(COALESCE(status, '')) IN (
                  'in transit',
                  'in-transit',
                  'out for delivery',
                  'out-for-delivery',
                  'delivered',
                  'completed'
              );
        ELSE
            -- Order is still Approved & undispatched: restore On Hand and record matching active Reservation.
            SELECT id, quantity, reserved
            INTO v_inv
            FROM inventory
            WHERE id = rec.inventory_id
            FOR UPDATE;

            IF FOUND THEN
                v_qty_before := COALESCE(v_inv.quantity, 0)::NUMERIC(14, 2);
                v_qty_after := ROUND(v_qty_before + rec.qty, 2);
                v_res_before := GREATEST(0, COALESCE(v_inv.reserved, 0))::NUMERIC(14, 2);
                v_res_after := ROUND(v_res_before + rec.qty, 2);

                UPDATE inventory
                SET quantity = v_qty_after,
                    reserved = v_res_after
                WHERE id = rec.inventory_id;

                v_mov_reconcile_id := 'MOV-' || UPPER(SUBSTRING(MD5('RECONCILE-' || rec.order_id || '-' || rec.movement_id), 1, 12));
                v_mov_reserve_id := 'MOV-' || UPPER(SUBSTRING(MD5('RESERVE-' || rec.order_id || '-' || rec.movement_id), 1, 12));

                INSERT INTO inventory_movements (
                    id, inventory_id, warehouse_id, product_id, order_id,
                    movement_type, quantity_delta, quantity_before, quantity_after,
                    idempotency_key, performed_by, notes, created_at
                )
                VALUES (
                    v_mov_reconcile_id,
                    rec.inventory_id,
                    rec.warehouse_id,
                    rec.product_id,
                    rec.order_id,
                    'ORDER_APPROVAL_RECONCILE_RESTORE',
                    rec.qty,
                    v_qty_before,
                    v_qty_after,
                    'ORDER_APPROVAL_RECONCILE:' || rec.order_id,
                    'SYSTEM_MIGRATION_008',
                    'Reconciled legacy approval deduction back to On Hand pending warehouse dispatch for ' || rec.order_id,
                    NOW()
                )
                ON CONFLICT (idempotency_key) DO NOTHING;

                INSERT INTO inventory_movements (
                    id, inventory_id, warehouse_id, product_id, order_id,
                    movement_type, quantity_delta, quantity_before, quantity_after,
                    idempotency_key, performed_by, notes, created_at
                )
                VALUES (
                    v_mov_reserve_id,
                    rec.inventory_id,
                    rec.warehouse_id,
                    rec.product_id,
                    rec.order_id,
                    'ORDER_APPROVAL_RESERVATION',
                    rec.qty,
                    v_res_before,
                    v_res_after,
                    'ORDER_APPROVAL_RESERVATION:' || rec.order_id,
                    'SYSTEM_MIGRATION_008',
                    'Converted legacy approval deduction to active reservation pending warehouse dispatch for ' || rec.order_id,
                    NOW()
                )
                ON CONFLICT (idempotency_key) DO NOTHING;
            END IF;
        END IF;
    END LOOP;
END $$;
