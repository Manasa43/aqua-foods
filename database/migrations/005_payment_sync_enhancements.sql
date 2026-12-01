-- Migration 005: Payment synchronization enhancements for Phase 5.
-- Adds customer_id column to payments for direct foreign linking,
-- backfills customer_id from accounts for existing historical records,
-- and ensures indexing for payment synchronization performance.

ALTER TABLE payments ADD COLUMN IF NOT EXISTS customer_id TEXT;
CREATE INDEX IF NOT EXISTS idx_payments_customer_id ON payments (customer_id);

-- Backfill customer_id for historical records where payments.account_id matches accounts.id
UPDATE payments p
SET customer_id = a.customer_id
FROM accounts a
WHERE p.account_id = a.id
  AND p.customer_id IS NULL
  AND a.customer_id IS NOT NULL;

-- Backfill customer_id by matching customer name where customer_id is still NULL
UPDATE payments p
SET customer_id = c.id
FROM customers c
WHERE p.customer = c.name
  AND p.customer_id IS NULL;

