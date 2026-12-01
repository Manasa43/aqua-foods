-- Canonical PostgreSQL schema for AquaFoods.
-- Kept in sync with database/migrations/*.sql.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    market TEXT,
    contact TEXT,
    status TEXT,
    phone TEXT,
    address TEXT,
    qbo_customer_id TEXT,
    qbo_realm_id TEXT,
    CONSTRAINT check_qbo_mapping CHECK (
        (qbo_customer_id IS NULL AND qbo_realm_id IS NULL) OR
        (qbo_customer_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_customers_qbo_id ON customers (qbo_customer_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_qbo_realm_customer
    ON customers (qbo_realm_id, qbo_customer_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_customer_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    unit TEXT,
    price NUMERIC(14, 2) DEFAULT 0,
    category TEXT,
    specification TEXT,
    currency TEXT,
    market TEXT,
    updated TEXT,
    history TEXT,
    qbo_item_id TEXT,
    qbo_realm_id TEXT,
    CONSTRAINT check_products_qbo_mapping CHECK (
        (qbo_item_id IS NULL AND qbo_realm_id IS NULL) OR
        (qbo_item_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_products_qbo_item_id ON products (qbo_item_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_products_qbo_realm_item
    ON products (qbo_realm_id, qbo_item_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_item_id IS NOT NULL;


CREATE TABLE IF NOT EXISTS warehouses (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    manager TEXT,
    capacity TEXT,
    location TEXT
);

CREATE TABLE IF NOT EXISTS inventory (
    id TEXT PRIMARY KEY,
    unit TEXT,
    quantity NUMERIC(14, 2) DEFAULT 0,
    reserved NUMERIC(14, 2) DEFAULT 0,
    reorder_level NUMERIC(14, 2) DEFAULT 0,
    warehouse_id TEXT,
    product_id TEXT,
    lot_number TEXT,
    pallet_number TEXT,
    storage_location TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_inventory_warehouse_product
    ON inventory (warehouse_id, product_id)
    WHERE warehouse_id IS NOT NULL AND product_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    date TEXT,
    unit TEXT,
    price NUMERIC(14, 2),
    total NUMERIC(14, 2),
    status TEXT,
    product TEXT,
    customer TEXT,
    quantity NUMERIC(14, 2),
    warehouse TEXT,
    product_id TEXT,
    customer_id TEXT,
    warehouse_id TEXT,
    specification TEXT,
    order_type TEXT DEFAULT 'WAREHOUSE',
    created_by TEXT,
    rejection_reason TEXT,
    actual_vendor_cost NUMERIC(14, 2) DEFAULT 0,
    charges NUMERIC(14, 2) DEFAULT 0,
    gross_profit NUMERIC(14, 2) DEFAULT 0,
    margin_pct NUMERIC(14, 2) DEFAULT 0,
    invoice_id TEXT,
    status_history TEXT DEFAULT '[]',
    approved_by TEXT,
    approved_at TIMESTAMP WITH TIME ZONE,
    rejected_by TEXT,
    rejected_at TIMESTAMP WITH TIME ZONE,
    qbo_invoice_id TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_orders_status ON orders (status);
CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders (customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_invoice_id ON orders (invoice_id);

CREATE TABLE IF NOT EXISTS shipments (
    id TEXT PRIMARY KEY,
    eta TEXT,
    events TEXT,
    status TEXT,
    carrier TEXT,
    customer TEXT,
    order_id TEXT,
    warehouse TEXT,
    tracking_number TEXT,
    warehouse_id TEXT,
    created_by TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_shipments_order_id ON shipments (order_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_shipments_unique_order_id
    ON shipments (order_id)
    WHERE order_id IS NOT NULL
      AND id NOT IN ('SHP-2026-004', 'SHP-2026-005', 'SHP-2026-006');

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    paid NUMERIC(14, 2) DEFAULT 0,
    status TEXT,
    balance NUMERIC(14, 2) DEFAULT 0,
    customer TEXT,
    invoiced NUMERIC(14, 2) DEFAULT 0,
    customer_id TEXT,
    credit_limit NUMERIC(14, 2) DEFAULT 0,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_customer_id
    ON accounts (customer_id)
    WHERE customer_id IS NOT NULL;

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
    qbo_email_recipient TEXT,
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

CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY,
    date TEXT,
    amount NUMERIC(14, 2),
    method TEXT,
    status TEXT,
    customer TEXT,
    customer_id TEXT,
    reference TEXT,
    account_id TEXT,
    invoice_id TEXT,
    created_by TEXT,
    qbo_payment_id TEXT,
    qbo_realm_id TEXT,
    qbo_sync_token TEXT,
    source TEXT DEFAULT 'LOCAL',
    unapplied_amount NUMERIC(14, 2) DEFAULT 0,
    is_voided BOOLEAN DEFAULT FALSE,
    is_deleted BOOLEAN DEFAULT FALSE,
    raw_payload TEXT,
    synced_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT check_payments_qbo_mapping CHECK (
        (qbo_payment_id IS NULL AND qbo_realm_id IS NULL) OR
        (qbo_payment_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_qbo_realm_payment
    ON payments (qbo_realm_id, qbo_payment_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_payment_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_payments_customer_id ON payments (customer_id);
CREATE INDEX IF NOT EXISTS idx_payments_account_id ON payments (account_id);
CREATE INDEX IF NOT EXISTS idx_payments_invoice_id ON payments (invoice_id);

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

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    name TEXT,
    size TEXT,
    type TEXT,
    customer TEXT,
    order_id TEXT,
    uploaded TEXT,
    file_name TEXT,
    file_path TEXT,
    category TEXT DEFAULT 'CUSTOMER_DOC'
);

CREATE INDEX IF NOT EXISTS idx_attachments_order_id ON attachments (order_id);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    order_id TEXT,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    type TEXT DEFAULT 'ORDER_REJECTED',
    is_read BOOLEAN DEFAULT FALSE,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_id ON notifications (user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_order_id ON notifications (order_id);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users (email);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    used BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_reset_token ON password_reset_tokens (token);

CREATE TABLE IF NOT EXISTS quickbooks_tokens (
    id TEXT PRIMARY KEY,
    realm_id TEXT UNIQUE NOT NULL,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    access_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    refresh_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_quickbooks_realm_id ON quickbooks_tokens (realm_id);

CREATE TABLE IF NOT EXISTS app_data (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
