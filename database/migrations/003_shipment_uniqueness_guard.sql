-- Migration 003: Enforce single-shipment-per-order uniqueness at the PostgreSQL level
-- while preserving the 4 historical duplicate shipments recorded for legacy order ORD-152C48A96DDC
-- (SHP-2026-003, SHP-2026-004, SHP-2026-005, SHP-2026-006).
-- Excluding SHP-2026-004..006 from the partial unique index preserves all 4 historical records
-- untouched while still preventing any additional shipment from being inserted for ORD-152C48A96DDC
-- or any other order.

CREATE UNIQUE INDEX IF NOT EXISTS idx_shipments_unique_order_id
    ON shipments (order_id)
    WHERE order_id IS NOT NULL
      AND id NOT IN ('SHP-2026-004', 'SHP-2026-005', 'SHP-2026-006');

