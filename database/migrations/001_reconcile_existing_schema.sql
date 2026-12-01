-- Migration 001: Reconcile existing AquaFoods PostgreSQL schema without dropping tables or deleting data.
-- Preserves all existing operational records while aligning fresh-install DDL and existing-table columns.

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
    qbo_realm_id TEXT
);

ALTER TABLE customers ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS market TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS contact TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS phone TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS address TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS qbo_customer_id TEXT;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS qbo_realm_id TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'check_qbo_mapping'
    ) THEN
        ALTER TABLE customers ADD CONSTRAINT check_qbo_mapping CHECK (
            (qbo_customer_id IS NULL AND qbo_realm_id IS NULL) OR
            (qbo_customer_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
        );
    END IF;
END $$;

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
    qbo_realm_id TEXT
);

ALTER TABLE products ADD COLUMN IF NOT EXISTS unit TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS price NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE products ADD COLUMN IF NOT EXISTS category TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS specification TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS currency TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS market TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS updated TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS history TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS qbo_item_id TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS qbo_realm_id TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'check_products_qbo_mapping'
    ) THEN
        ALTER TABLE products ADD CONSTRAINT check_products_qbo_mapping CHECK (
            (qbo_item_id IS NULL AND qbo_realm_id IS NULL) OR
            (qbo_item_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
        );
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_products_qbo_item_id ON products (qbo_item_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_products_qbo_realm_item
    ON products (qbo_realm_id, qbo_item_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_item_id IS NOT NULL;


CREATE TABLE IF NOT EXISTS packers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    status TEXT,
    location TEXT,
    contact TEXT,
    capacity TEXT,
    certifications TEXT,
    specialties TEXT
);

ALTER TABLE packers ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS location TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS contact TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS capacity TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS certifications TEXT;
ALTER TABLE packers ADD COLUMN IF NOT EXISTS specialties TEXT;


CREATE TABLE IF NOT EXISTS warehouses (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    manager TEXT,
    capacity TEXT,
    location TEXT
);

ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS manager TEXT;
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS capacity TEXT;
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS location TEXT;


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

ALTER TABLE inventory ADD COLUMN IF NOT EXISTS unit TEXT;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS quantity NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS reserved NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS reorder_level NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS warehouse_id TEXT;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS product_id TEXT;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS lot_number TEXT;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS pallet_number TEXT;
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_location TEXT;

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
    packer_id TEXT,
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

ALTER TABLE orders ADD COLUMN IF NOT EXISTS date TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS unit TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS price NUMERIC(14, 2);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total NUMERIC(14, 2);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS product TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS customer TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS quantity NUMERIC(14, 2);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS warehouse TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS product_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS customer_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS warehouse_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS specification TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS order_type TEXT DEFAULT 'WAREHOUSE';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS packer_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_by TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejection_reason TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS actual_vendor_cost NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS charges NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS gross_profit NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS margin_pct NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS invoice_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS status_history TEXT DEFAULT '[]';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS approved_by TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejected_by TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS qbo_invoice_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;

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

ALTER TABLE shipments ADD COLUMN IF NOT EXISTS eta TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS events TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS carrier TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS customer TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS order_id TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS warehouse TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS tracking_number TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS warehouse_id TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS created_by TEXT;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;

CREATE INDEX IF NOT EXISTS idx_shipments_order_id ON shipments (order_id);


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

ALTER TABLE accounts ADD COLUMN IF NOT EXISTS paid NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS balance NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS customer TEXT;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS invoiced NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS customer_id TEXT;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS credit_limit NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;

CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_customer_id
    ON accounts (customer_id)
    WHERE customer_id IS NOT NULL;


CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY,
    date TEXT,
    amount NUMERIC(14, 2),
    method TEXT,
    status TEXT,
    customer TEXT,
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
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE payments ADD COLUMN IF NOT EXISTS date TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS amount NUMERIC(14, 2);
ALTER TABLE payments ADD COLUMN IF NOT EXISTS method TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS customer TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS reference TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS account_id TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS invoice_id TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS created_by TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS qbo_payment_id TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS qbo_realm_id TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS qbo_sync_token TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'LOCAL';
ALTER TABLE payments ADD COLUMN IF NOT EXISTS unapplied_amount NUMERIC(14, 2) DEFAULT 0;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS is_voided BOOLEAN DEFAULT FALSE;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN DEFAULT FALSE;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS raw_payload TEXT;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS synced_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'check_payments_qbo_mapping'
    ) THEN
        ALTER TABLE payments ADD CONSTRAINT check_payments_qbo_mapping CHECK (
            (qbo_payment_id IS NULL AND qbo_realm_id IS NULL) OR
            (qbo_payment_id IS NOT NULL AND qbo_realm_id IS NOT NULL)
        );
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_qbo_realm_payment
    ON payments (qbo_realm_id, qbo_payment_id)
    WHERE qbo_realm_id IS NOT NULL AND qbo_payment_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_payments_account_id ON payments (account_id);
CREATE INDEX IF NOT EXISTS idx_payments_invoice_id ON payments (invoice_id);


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

ALTER TABLE attachments ADD COLUMN IF NOT EXISTS name TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS size TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS type TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS customer TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS order_id TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS uploaded TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS file_name TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS file_path TEXT;
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS category TEXT DEFAULT 'CUSTOMER_DOC';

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

