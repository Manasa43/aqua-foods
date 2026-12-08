-- Migration 007: Support partial shipment delivery quantity tracking on shipments
-- and ensure inventory reserved values are non-negative.

ALTER TABLE shipments
    ADD COLUMN IF NOT EXISTS delivered_quantity NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (delivered_quantity >= 0);

UPDATE inventory
SET reserved = 0
WHERE reserved IS NULL OR reserved < 0;
