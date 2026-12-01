-- Migration 002: Add workflow and QuickBooks integration structures:
-- invoices, inventory_movements, quickbooks_outbox, quickbooks_sync_state, payment_allocations.

CREATE TABLE IF NOT EXISTS invoices (
    id TEXT PRIMARY KEY,
    invoice_number TEXT UNIQUE NOT NULL,
    order_id TEXT UNIQUE NOT NULL REFERENCES orders(id),
    customer_id TEXT NOT NULL REFERENCES customers(id),
    account_id TEXT REFERENCES accounts(id),
    product_id TEXT NOT NULL,
    quantity NUMERIC(14, 2) NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(14, 2) NOT NULL CHECK (unit_price >= 0),
    total_amount NUMERIC(14, 2) NOT NULL CHECK (total_amount >= 0),
    paid_amount NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (paid_amount >= 0),
    balance_due NUMERIC(14, 2) NOT NULL CHECK (balance_due >= 0),
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL DEFAULT 'OPEN',
    qbo_invoice_id TEXT,
    qbo_realm_id TEXT,
    qbo_sync_token TEXT,
    qbo_doc_number TEXT,
    qbo_sync_status TEXT NOT NULL DEFAULT 'PENDING',
    qbo_email_status TEXT NOT NULL DEFAULT 'NOT_SENT',
    qbo_last_error TEXT,
    qbo_synced_at TIMESTAMP WITH TIME ZONE,
    qbo_email_sent_at TIMESTAMP WITH TIME ZONE,
    issued_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    due_date DATE,
    created_by TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT check_invoices_qbo_mapping CHECK (
        (qbo_invoice_id IS NULL AND qbo_realm_id IS NULL) OR
        (qbo_invoice_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_invoices_qbo_realm_invoice
    ON invoices (qbo_realm_id, qbo_invoice_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_invoice_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_invoices_customer_id ON invoices (customer_id);
CREATE INDEX IF NOT EXISTS idx_invoices_account_id ON invoices (account_id);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices (status);
CREATE INDEX IF NOT EXISTS idx_invoices_qbo_sync_status ON invoices (qbo_sync_status);


CREATE TABLE IF NOT EXISTS inventory_movements (
    id TEXT PRIMARY KEY,
    inventory_id TEXT NOT NULL REFERENCES inventory(id),
    warehouse_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    order_id TEXT REFERENCES orders(id),
    movement_type TEXT NOT NULL,
    quantity_delta NUMERIC(14, 2) NOT NULL,
    quantity_before NUMERIC(14, 2) NOT NULL,
    quantity_after NUMERIC(14, 2) NOT NULL,
    idempotency_key TEXT UNIQUE,
    performed_by TEXT,
    notes TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_inventory_movements_inventory_id ON inventory_movements (inventory_id);
CREATE INDEX IF NOT EXISTS idx_inventory_movements_order_id ON inventory_movements (order_id);
CREATE INDEX IF NOT EXISTS idx_inventory_movements_created_at ON inventory_movements (created_at);


CREATE TABLE IF NOT EXISTS quickbooks_outbox (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_attempt_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    locked_at TIMESTAMP WITH TIME ZONE,
    locked_by TEXT,
    last_error TEXT,
    qbo_realm_id TEXT,
    qbo_entity_id TEXT,
    completed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_qbo_outbox_status_next_attempt
    ON quickbooks_outbox (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_qbo_outbox_entity
    ON quickbooks_outbox (entity_type, entity_id);


CREATE TABLE IF NOT EXISTS quickbooks_sync_state (
    id TEXT PRIMARY KEY,
    realm_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    last_synced_at TIMESTAMP WITH TIME ZONE,
    last_qbo_updated_time TIMESTAMP WITH TIME ZONE,
    last_status TEXT NOT NULL DEFAULT 'IDLE',
    last_error TEXT,
    records_processed INTEGER NOT NULL DEFAULT 0,
    metadata TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (realm_id, entity_type)
);

CREATE INDEX IF NOT EXISTS idx_qbo_sync_state_realm_entity
    ON quickbooks_sync_state (realm_id, entity_type);


CREATE TABLE IF NOT EXISTS payment_allocations (
    id TEXT PRIMARY KEY,
    payment_id TEXT NOT NULL REFERENCES payments(id) ON DELETE CASCADE,
    invoice_id TEXT NOT NULL REFERENCES invoices(id),
    allocated_amount NUMERIC(14, 2) NOT NULL CHECK (allocated_amount >= 0),
    qbo_payment_id TEXT,
    qbo_invoice_id TEXT,
    qbo_realm_id TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (payment_id, invoice_id)
);

CREATE INDEX IF NOT EXISTS idx_payment_allocations_payment_id ON payment_allocations (payment_id);
CREATE INDEX IF NOT EXISTS idx_payment_allocations_invoice_id ON payment_allocations (invoice_id);
CREATE INDEX IF NOT EXISTS idx_payment_allocations_qbo_payment_id
    ON payment_allocations (qbo_realm_id, qbo_payment_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_payment_id IS NOT NULL;

