import json
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from .connection import connect, ensure_schema


def _iso_or_none(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


# ============================================================
# LOAD CUSTOMERS
# ============================================================

def _load_customers(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            name,
            email,
            market,
            contact,
            status,
            phone,
            address,
            qbo_customer_id,
            qbo_realm_id
        FROM customers
        ORDER BY id
        """
    ).fetchall()

    return [
        {
            'id': row['id'],
            'name': row['name'],
            'email': row['email'],
            'market': row['market'],
            'contact': row['contact'],
            'status': row['status'],
            'phone': row.get('phone'),
            'address': row.get('address'),
            'qbo_customer_id': row.get('qbo_customer_id'),
            'qbo_realm_id': row.get('qbo_realm_id'),
        }
        for row in rows
    ]


# ============================================================
# LOAD PRODUCTS
# ============================================================

def _load_products(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            name,
            unit,
            price,
            category,
            specification,
            currency,
            market,
            updated,
            history,
            qbo_item_id,
            qbo_realm_id
        FROM products
        ORDER BY id
        """
    ).fetchall()

    products = []

    for row in rows:
        history = row['history']

        if isinstance(history, str):
            try:
                history = json.loads(history)
            except (TypeError, ValueError):
                history = []

        if history is None:
            history = []

        products.append(
            {
                'id': row['id'],
                'name': row['name'],
                'unit': row['unit'],
                'price': (
                    float(row['price'])
                    if row['price'] is not None
                    else 0
                ),
                'category': row['category'],
                'specification': row['specification'],
                'currency': row['currency'],
                'market': row['market'],
                'updated': row['updated'],
                'history': history,
                'qbo_item_id': row.get('qbo_item_id'),
                'qbo_realm_id': row.get('qbo_realm_id'),
            }
        )

    return products


# ============================================================
# LOAD INVENTORY
# ============================================================

def _load_inventory(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            warehouse_id,
            product_id,
            quantity,
            reserved,
            reorder_level,
            unit,
            lot_number,
            pallet_number,
            storage_location
        FROM inventory
        ORDER BY id
        """
    ).fetchall()

    items = []
    for row in rows:
        qty = (
            round(float(row['quantity']), 2)
            if row['quantity'] is not None
            else 0.0
        )
        res = (
            max(0.0, round(float(row['reserved']), 2))
            if row['reserved'] is not None
            else 0.0
        )
        avail = max(0.0, round(qty - res, 2))
        reorder = (
            round(float(row['reorder_level']), 2)
            if row['reorder_level'] is not None
            else 0.0
        )
        items.append(
            {
                'id': row['id'],
                'warehouse_id': row['warehouse_id'],
                'product_id': row['product_id'],
                'quantity': qty,
                'reserved': res,
                'available': avail,
                'reorder_level': reorder,
                'status': 'Low Stock' if avail <= reorder else 'In Stock',
                'unit': row['unit'],
                'lot_number': row.get('lot_number') or None,
                'pallet_number': row.get('pallet_number') or None,
                'storage_location': row.get('storage_location') or None,
            }
        )
    return items


# ============================================================
# LOAD WAREHOUSES
# ============================================================

def _load_warehouses(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            name,
            manager,
            capacity,
            location
        FROM warehouses
        ORDER BY id
        """
    ).fetchall()

    return [
        {
            'id': row['id'],
            'name': row['name'],
            'manager': row['manager'],
            'capacity': row['capacity'],
            'location': row['location'],
        }
        for row in rows
    ]


# ============================================================
# LOAD ORDERS
# ============================================================

def _load_orders(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            date,
            unit,
            price,
            total,
            status,
            product,
            customer,
            quantity,
            warehouse,
            product_id,
            customer_id,
            warehouse_id,
            specification,
            created_by,
            rejection_reason,
            status_history,
            invoice_id,
            approved_by,
            approved_at,
            rejected_by,
            rejected_at,
            qbo_invoice_id
        FROM orders
        ORDER BY id
        """
    ).fetchall()

    orders_list = []
    for row in rows:
        history = row.get('status_history')
        if isinstance(history, str):
            try:
                history = json.loads(history)
            except (TypeError, ValueError):
                history = []
        if history is None:
            history = []

        orders_list.append({
            'id': row['id'],
            'date': row['date'],
            'unit': row['unit'],
            'price': (
                float(row['price'])
                if row['price'] is not None
                else 0
            ),
            'total': (
                float(row['total'])
                if row['total'] is not None
                else 0
            ),
            'status': row['status'],
            'product': row['product'],
            'customer': row['customer'],
            'quantity': (
                float(row['quantity'])
                if row['quantity'] is not None
                else 0
            ),
            'warehouse': row['warehouse'],
            'product_id': row['product_id'],
            'customer_id': row['customer_id'],
            'warehouse_id': row['warehouse_id'],
            'specification': row['specification'],
            'created_by': row.get('created_by'),
            'rejection_reason': row.get('rejection_reason'),
            'status_history': history,
            'invoice_id': row.get('invoice_id'),
            'approved_by': row.get('approved_by'),
            'approved_at': _iso_or_none(row.get('approved_at')),
            'rejected_by': row.get('rejected_by'),
            'rejected_at': _iso_or_none(row.get('rejected_at')),
            'qbo_invoice_id': row.get('qbo_invoice_id'),
        })
    return orders_list


# ============================================================
# LOAD SHIPMENTS
# ============================================================

def _load_shipments(connection):
    rows = connection.execute(
        """
        SELECT
            s.id,
            s.eta,
            s.events,
            s.status,
            s.carrier,
            s.customer,
            s.order_id,
            s.warehouse,
            s.warehouse_id,
            s.tracking_number,
            COALESCE(s.delivered_quantity, 0) AS delivered_quantity,
            s.created_by,
            s.created_at,
            s.updated_at,
            o.product,
            o.product_id,
            o.quantity,
            o.unit
        FROM shipments s
        LEFT JOIN orders o ON s.order_id = o.id
        ORDER BY COALESCE(s.created_at, CURRENT_TIMESTAMP) DESC, s.id
        """
    ).fetchall()

    shipments = []

    for row in rows:
        events = row['events']

        if isinstance(events, str):
            try:
                events = json.loads(events)
            except (TypeError, ValueError):
                events = []

        if events is None:
            events = []

        created_at = row.get('created_at')
        updated_at = row.get('updated_at')
        shipments.append(
            {
                'id': row['id'],
                'eta': row['eta'],
                'events': events,
                'status': row['status'],
                'carrier': row['carrier'],
                'customer': row['customer'],
                'order_id': row['order_id'],
                'warehouse': row['warehouse'],
                'warehouse_id': row.get('warehouse_id'),
                'tracking_number': row['tracking_number'],
                'delivered_quantity': (
                    float(row['delivered_quantity'])
                    if row.get('delivered_quantity') is not None
                    else 0.0
                ),
                'created_by': row.get('created_by'),
                'created_at': (
                    created_at.isoformat() if hasattr(created_at, 'isoformat') else created_at
                ),
                'updated_at': (
                    updated_at.isoformat() if hasattr(updated_at, 'isoformat') else updated_at
                ),
                'product': row.get('product'),
                'product_id': row.get('product_id'),
                'quantity': (
                    float(row['quantity'])
                    if row.get('quantity') is not None
                    else None
                ),
                'unit': row.get('unit'),
            }
        )

    return shipments


# ============================================================
# LOAD ACCOUNTS
# ============================================================

def _load_accounts(connection):
    rows = connection.execute(
        """
        SELECT
            a.id,
            a.paid,
            a.status,
            a.balance,
            a.customer,
            a.invoiced,
            a.customer_id,
            a.credit_limit,
            (
                SELECT o.id
                FROM orders o
                WHERE o.customer_id = a.customer_id
                ORDER BY (CASE WHEN o.status = 'Approved' THEN 1 ELSE 2 END), o.id DESC
                LIMIT 1
            ) AS order_id
        FROM accounts a
        ORDER BY a.id
        """
    ).fetchall()

    return [
        {
            'id': row['id'],
            'paid': (
                float(row['paid'])
                if row['paid'] is not None
                else 0
            ),
            'status': row['status'],
            'balance': (
                float(row['balance'])
                if row['balance'] is not None
                else 0
            ),
            'customer': row['customer'],
            'invoiced': (
                float(row['invoiced'])
                if row['invoiced'] is not None
                else 0
            ),
            'customer_id': row['customer_id'],
            'credit_limit': (
                float(row['credit_limit'])
                if row['credit_limit'] is not None
                else 0
            ),
            'order_id': row['order_id'],
        }
        for row in rows
    ]


# ============================================================
# LOAD INVOICES
# ============================================================

def _load_invoices(connection):
    rows = connection.execute(
        """
        SELECT
            i.id,
            i.invoice_number,
            i.order_id,
            i.customer_id,
            c.name AS customer_name,
            c.email AS customer_email,
            i.account_id,
            i.product_id,
            p.name AS product_name,
            i.quantity,
            i.unit_price,
            i.total_amount,
            i.paid_amount,
            i.balance_due,
            i.currency,
            i.status,
            i.qbo_invoice_id,
            i.qbo_realm_id,
            i.qbo_sync_token,
            i.qbo_doc_number,
            i.qbo_sync_status,
            i.qbo_email_status,
            i.qbo_last_error,
            i.qbo_synced_at,
            i.qbo_email_sent_at,
            i.qbo_email_recipient,
            i.issued_at,
            i.due_date,
            i.created_by,
            i.created_at,
            i.updated_at,
            ob.id AS outbox_id,
            ob.status AS outbox_status,
            ob.attempts AS outbox_attempts,
            ob.max_attempts AS outbox_max_attempts,
            ob.next_attempt_at AS outbox_next_attempt_at,
            ob.last_error AS outbox_last_error
        FROM invoices i
        LEFT JOIN customers c ON i.customer_id = c.id
        LEFT JOIN products p ON i.product_id = p.id
        LEFT JOIN LATERAL (
            SELECT id, status, attempts, max_attempts, next_attempt_at, last_error
            FROM quickbooks_outbox q
            WHERE q.entity_type = 'INVOICE' AND q.entity_id = i.id
            ORDER BY q.created_at DESC
            LIMIT 1
        ) ob ON TRUE
        ORDER BY i.created_at DESC, i.id DESC
        """
    ).fetchall()

    return [
        {
            'id': row['id'],
            'invoice_number': row['invoice_number'],
            'order_id': row['order_id'],
            'customer_id': row['customer_id'],
            'customer': row.get('customer_name'),
            'customer_email': row.get('customer_email'),
            'account_id': row.get('account_id'),
            'product_id': row['product_id'],
            'product': row.get('product_name'),
            'quantity': float(row['quantity']) if row['quantity'] is not None else 0.0,
            'unit_price': float(row['unit_price']) if row['unit_price'] is not None else 0.0,
            'total_amount': float(row['total_amount']) if row['total_amount'] is not None else 0.0,
            'paid_amount': float(row['paid_amount']) if row['paid_amount'] is not None else 0.0,
            'balance_due': float(row['balance_due']) if row['balance_due'] is not None else 0.0,
            'currency': row['currency'],
            'status': row['status'],
            'qbo_invoice_id': row.get('qbo_invoice_id'),
            'qbo_realm_id': row.get('qbo_realm_id'),
            'qbo_sync_token': row.get('qbo_sync_token'),
            'qbo_doc_number': row.get('qbo_doc_number'),
            'qbo_sync_status': row['qbo_sync_status'],
            'qbo_email_status': row['qbo_email_status'],
            'qbo_last_error': row.get('qbo_last_error'),
            'qbo_synced_at': _iso_or_none(row.get('qbo_synced_at')),
            'qbo_email_sent_at': _iso_or_none(row.get('qbo_email_sent_at')),
            'qbo_email_recipient': row.get('qbo_email_recipient'),
            'issued_at': _iso_or_none(row.get('issued_at')),
            'due_date': _iso_or_none(row.get('due_date')),
            'created_by': row.get('created_by'),
            'created_at': _iso_or_none(row.get('created_at')),
            'updated_at': _iso_or_none(row.get('updated_at')),
            'outbox_id': row.get('outbox_id'),
            'outbox_status': row.get('outbox_status'),
            'outbox_attempts': int(row['outbox_attempts']) if row.get('outbox_attempts') is not None else 0,
            'outbox_max_attempts': int(row['outbox_max_attempts']) if row.get('outbox_max_attempts') is not None else 5,
            'outbox_next_attempt_at': _iso_or_none(row.get('outbox_next_attempt_at')),
            'outbox_last_error': row.get('outbox_last_error'),
        }
        for row in rows
    ]


def get_invoice_by_id(connection, invoice_id: str):
    invoices_list = _load_invoices(connection)
    return next((inv for inv in invoices_list if inv['id'] == invoice_id), None)


# ============================================================
# LOAD PAYMENTS & ALLOCATIONS
# ============================================================

def _load_payments(connection):
    rows = connection.execute(
        """
        SELECT
            p.id,
            p.date,
            p.amount,
            p.method,
            p.status,
            p.customer,
            p.customer_id,
            p.reference,
            p.account_id,
            p.invoice_id,
            p.created_by,
            p.qbo_payment_id,
            p.qbo_realm_id,
            p.qbo_sync_token,
            p.source,
            p.unapplied_amount,
            p.is_voided,
            p.is_deleted,
            p.synced_at,
            p.created_at,
            p.updated_at
        FROM payments p
        ORDER BY p.date DESC, p.id DESC
        """
    ).fetchall()

    try:
        alloc_rows = connection.execute(
            """
            SELECT
                pa.id,
                pa.payment_id,
                pa.invoice_id,
                pa.allocated_amount,
                pa.qbo_payment_id,
                pa.qbo_invoice_id,
                pa.qbo_realm_id,
                inv.invoice_number
            FROM payment_allocations pa
            LEFT JOIN invoices inv ON pa.invoice_id = inv.id
            ORDER BY pa.created_at ASC
            """
        ).fetchall()
    except Exception:
        alloc_rows = []

    allocs_by_payment: Dict[str, list] = {}
    for a in alloc_rows:
        pid = a['payment_id']
        allocs_by_payment.setdefault(pid, []).append({
            'id': a['id'],
            'payment_id': a['payment_id'],
            'invoice_id': a['invoice_id'],
            'invoice_number': a.get('invoice_number'),
            'allocated_amount': float(a['allocated_amount']) if a['allocated_amount'] is not None else 0.0,
            'qbo_payment_id': a.get('qbo_payment_id'),
            'qbo_invoice_id': a.get('qbo_invoice_id'),
            'qbo_realm_id': a.get('qbo_realm_id'),
        })

    return [
        {
            'id': row['id'],
            'date': row['date'],
            'amount': (
                float(row['amount'])
                if row['amount'] is not None
                else 0
            ),
            'method': row['method'],
            'status': row['status'],
            'customer': row['customer'],
            'customer_id': row.get('customer_id'),
            'reference': row['reference'],
            'account_id': row['account_id'],
            'invoice_id': row.get('invoice_id'),
            'created_by': row.get('created_by'),
            'qbo_payment_id': row.get('qbo_payment_id'),
            'qbo_realm_id': row.get('qbo_realm_id'),
            'qbo_sync_token': row.get('qbo_sync_token'),
            'source': row.get('source') or 'LOCAL',
            'unapplied_amount': (
                float(row['unapplied_amount'])
                if row.get('unapplied_amount') is not None
                else 0.0
            ),
            'is_voided': bool(row.get('is_voided', False)),
            'is_deleted': bool(row.get('is_deleted', False)),
            'synced_at': _iso_or_none(row.get('synced_at')),
            'allocations': allocs_by_payment.get(row['id'], []),
        }
        for row in rows
    ]


def _load_payment_allocations(connection, payment_id: Optional[str] = None, invoice_id: Optional[str] = None):
    clauses = []
    params = []
    if payment_id:
        clauses.append("payment_id = %s")
        params.append(payment_id)
    if invoice_id:
        clauses.append("invoice_id = %s")
        params.append(invoice_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = connection.execute(
        f"""
        SELECT
            id,
            payment_id,
            invoice_id,
            allocated_amount,
            qbo_payment_id,
            qbo_invoice_id,
            qbo_realm_id,
            created_at,
            updated_at
        FROM payment_allocations
        {where_sql}
        ORDER BY created_at DESC, id DESC
        """,
        tuple(params),
    ).fetchall()

    return [
        {
            'id': row['id'],
            'payment_id': row['payment_id'],
            'invoice_id': row['invoice_id'],
            'allocated_amount': float(row['allocated_amount']) if row['allocated_amount'] is not None else 0.0,
            'qbo_payment_id': row.get('qbo_payment_id'),
            'qbo_invoice_id': row.get('qbo_invoice_id'),
            'qbo_realm_id': row.get('qbo_realm_id'),
            'created_at': _iso_or_none(row.get('created_at')),
            'updated_at': _iso_or_none(row.get('updated_at')),
        }
        for row in rows
    ]


def _load_inventory_movements(connection, order_id: Optional[str] = None):
    if order_id:
        rows = connection.execute(
            """
            SELECT id, inventory_id, warehouse_id, product_id, order_id, movement_type,
                   quantity_delta, quantity_before, quantity_after, idempotency_key,
                   performed_by, notes, created_at
            FROM inventory_movements
            WHERE order_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (order_id,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, inventory_id, warehouse_id, product_id, order_id, movement_type,
                   quantity_delta, quantity_before, quantity_after, idempotency_key,
                   performed_by, notes, created_at
            FROM inventory_movements
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()

    return [
        {
            'id': row['id'],
            'inventory_id': row['inventory_id'],
            'warehouse_id': row['warehouse_id'],
            'product_id': row['product_id'],
            'order_id': row.get('order_id'),
            'movement_type': row['movement_type'],
            'quantity_delta': float(row['quantity_delta']),
            'quantity_before': float(row['quantity_before']),
            'quantity_after': float(row['quantity_after']),
            'idempotency_key': row.get('idempotency_key'),
            'performed_by': row.get('performed_by'),
            'notes': row.get('notes'),
            'created_at': _iso_or_none(row.get('created_at')),
        }
        for row in rows
    ]


def _load_quickbooks_outbox(connection, status: Optional[str] = None):
    if status:
        rows = connection.execute(
            """
            SELECT id, job_type, entity_type, entity_id, idempotency_key, payload,
                   status, attempts, max_attempts, next_attempt_at, locked_at, locked_by,
                   last_error, qbo_realm_id, qbo_entity_id, completed_at, created_at, updated_at
            FROM quickbooks_outbox
            WHERE status = %s
            ORDER BY created_at DESC
            """,
            (status,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, job_type, entity_type, entity_id, idempotency_key, payload,
                   status, attempts, max_attempts, next_attempt_at, locked_at, locked_by,
                   last_error, qbo_realm_id, qbo_entity_id, completed_at, created_at, updated_at
            FROM quickbooks_outbox
            ORDER BY created_at DESC
            """
        ).fetchall()

    return [
        {
            'id': row['id'],
            'job_type': row['job_type'],
            'entity_type': row['entity_type'],
            'entity_id': row['entity_id'],
            'idempotency_key': row['idempotency_key'],
            'payload': row['payload'],
            'status': row['status'],
            'attempts': int(row['attempts']),
            'max_attempts': int(row['max_attempts']),
            'next_attempt_at': _iso_or_none(row.get('next_attempt_at')),
            'locked_at': _iso_or_none(row.get('locked_at')),
            'locked_by': row.get('locked_by'),
            'last_error': row.get('last_error'),
            'qbo_realm_id': row.get('qbo_realm_id'),
            'qbo_entity_id': row.get('qbo_entity_id'),
            'completed_at': _iso_or_none(row.get('completed_at')),
            'created_at': _iso_or_none(row.get('created_at')),
            'updated_at': _iso_or_none(row.get('updated_at')),
        }
        for row in rows
    ]


def _load_quickbooks_sync_state(connection, realm_id: Optional[str] = None):
    if realm_id:
        rows = connection.execute(
            """
            SELECT id, realm_id, entity_type, last_synced_at, last_qbo_updated_time,
                   last_status, last_error, records_processed, metadata, created_at, updated_at
            FROM quickbooks_sync_state
            WHERE realm_id = %s
            ORDER BY entity_type ASC
            """,
            (realm_id,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, realm_id, entity_type, last_synced_at, last_qbo_updated_time,
                   last_status, last_error, records_processed, metadata, created_at, updated_at
            FROM quickbooks_sync_state
            ORDER BY realm_id ASC, entity_type ASC
            """
        ).fetchall()

    return [
        {
            'id': row['id'],
            'realm_id': row['realm_id'],
            'entity_type': row['entity_type'],
            'last_synced_at': _iso_or_none(row.get('last_synced_at')),
            'last_qbo_updated_time': _iso_or_none(row.get('last_qbo_updated_time')),
            'last_status': row['last_status'],
            'last_error': row.get('last_error'),
            'records_processed': int(row['records_processed'] or 0),
            'metadata': row.get('metadata'),
            'created_at': _iso_or_none(row.get('created_at')),
            'updated_at': _iso_or_none(row.get('updated_at')),
        }
        for row in rows
    ]


# ============================================================
# LOAD ATTACHMENTS
# ============================================================

def _load_attachments(connection):
    rows = connection.execute(
        """
        SELECT
            id,
            name,
            size,
            type,
            customer,
            order_id,
            uploaded,
            file_name,
            file_path,
            category
        FROM attachments
        ORDER BY id
        """
    ).fetchall()

    return [
        {
            'id': row['id'],
            'name': row['name'],
            'size': row['size'],
            'type': row['type'],
            'customer': row['customer'],
            'order_id': row['order_id'],
            'uploaded': row['uploaded'],
            'file_name': row['file_name'],
            'file_path': row.get('file_path'),
            'category': row.get('category'),
        }
        for row in rows
    ]


# ============================================================
# LOAD ALL MASTER DATA
# ============================================================

def load_master_data(config):
    connection = connect(config)

    try:
        return {
            'customers': _load_customers(connection),
            'products': _load_products(connection),
            'inventory': _load_inventory(connection),
            'warehouses': _load_warehouses(connection),
            'orders': _load_orders(connection),
            'shipments': _load_shipments(connection),
            'accounts': _load_accounts(connection),
            'invoices': _load_invoices(connection),
            'payments': _load_payments(connection),
            'attachments': _load_attachments(connection),
            'notifications': _load_notifications(connection),
        }

    finally:
        connection.close()


# ============================================================
# LOAD NOTIFICATIONS
# ============================================================

def _load_notifications(connection, user_id=None):
    if user_id:
        rows = connection.execute(
            """
            SELECT id, user_id, order_id, title, message, type, is_read, created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC
            """,
            (user_id,)
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, user_id, order_id, title, message, type, is_read, created_at
            FROM notifications
            ORDER BY created_at DESC
            """
        ).fetchall()

    return [
        {
            'id': row['id'],
            'user_id': row['user_id'],
            'order_id': row['order_id'],
            'title': row['title'],
            'message': row['message'],
            'type': row['type'],
            'is_read': bool(row['is_read']),
            'created_at': row['created_at'],
        }
        for row in rows
    ]


def _save_notifications(connection, notifications):
    for item in notifications:
        connection.execute(
            """
            INSERT INTO notifications
                (id, user_id, order_id, title, message, type, is_read, created_at)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                user_id = EXCLUDED.user_id,
                order_id = EXCLUDED.order_id,
                title = EXCLUDED.title,
                message = EXCLUDED.message,
                type = EXCLUDED.type,
                is_read = EXCLUDED.is_read,
                created_at = EXCLUDED.created_at
            """,
            (
                item.get('id'),
                item.get('user_id'),
                item.get('order_id'),
                item.get('title'),
                item.get('message'),
                item.get('type', 'ORDER_REJECTED'),
                bool(item.get('is_read', False)),
                item.get('created_at'),
            ),
        )


def create_notification(config, user_id, order_id, title, message, notif_type='ORDER_REJECTED'):
    connection = connect(config)
    try:
        notif_id = f"NTF-{uuid4().hex[:10].upper()}"
        now_iso = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """
            INSERT INTO notifications (id, user_id, order_id, title, message, type, is_read, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (notif_id, user_id, order_id, title, message, notif_type, False, now_iso)
        )
        connection.commit()
        return {
            'id': notif_id,
            'user_id': user_id,
            'order_id': order_id,
            'title': title,
            'message': message,
            'type': notif_type,
            'is_read': False,
            'created_at': now_iso,
        }
    finally:
        connection.close()


def mark_notification_read(config, notification_id):
    connection = connect(config)
    try:
        connection.execute(
            "UPDATE notifications SET is_read = TRUE WHERE id = %s",
            (notification_id,)
        )
        connection.commit()
    finally:
        connection.close()


def mark_order_notifications_read(config, order_id):
    connection = connect(config)
    try:
        connection.execute(
            "UPDATE notifications SET is_read = TRUE WHERE order_id = %s",
            (order_id,)
        )
        connection.commit()
    finally:
        connection.close()


# ============================================================
# SAVE CUSTOMERS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_customers(connection, customers):
    for item in customers:
        connection.execute(
            """
            INSERT INTO customers
                (id, name, email, market, contact, status, phone, address, qbo_customer_id, qbo_realm_id)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                email = EXCLUDED.email,
                market = COALESCE(EXCLUDED.market, customers.market),
                contact = EXCLUDED.contact,
                status = EXCLUDED.status,
                phone = COALESCE(EXCLUDED.phone, customers.phone),
                address = COALESCE(EXCLUDED.address, customers.address),
                qbo_customer_id = EXCLUDED.qbo_customer_id,
                qbo_realm_id = EXCLUDED.qbo_realm_id
            """,
            (
                item.get('id'),
                item.get('name'),
                item.get('email'),
                item.get('market'),
                item.get('contact'),
                item.get('status'),
                item.get('phone'),
                item.get('address'),
                item.get('qbo_customer_id'),
                item.get('qbo_realm_id'),
            ),
        )


# ============================================================
# CUSTOMER & PRODUCT QUICKBOOKS MAPPING HELPERS
# ============================================================

def update_customer_qbo_mapping(
    connection,
    customer_id: str,
    qbo_customer_id: Optional[str] = None,
    qbo_realm_id: Optional[str] = None,
) -> bool:
    """
    Update QuickBooks Customer ID and Realm ID for an AquaFoods customer.
    Both fields must either be populated together or both be None.
    Returns True if a customer record was updated, False if not found.
    """
    if (qbo_customer_id is None) != (qbo_realm_id is None):
        raise ValueError("qbo_customer_id and qbo_realm_id must both be populated or both be None.")

    cursor = connection.execute(
        """
        UPDATE customers
        SET
            qbo_customer_id = %s,
            qbo_realm_id = %s
        WHERE id = %s
        """,
        (qbo_customer_id, qbo_realm_id, customer_id),
    )
    return bool(cursor.rowcount and cursor.rowcount > 0)


def set_customer_qbo_mapping(
    config,
    customer_id: str,
    qbo_customer_id: Optional[str] = None,
    qbo_realm_id: Optional[str] = None,
) -> bool:
    """Update QuickBooks mapping on a customer record and commit."""
    connection = connect(config)
    try:
        updated = update_customer_qbo_mapping(connection, customer_id, qbo_customer_id, qbo_realm_id)
        connection.commit()
        return updated
    finally:
        connection.close()


def get_customer_by_id(connection, customer_id: str):
    """Fetch a single customer record by AquaFoods ID."""
    row = connection.execute(
        """
        SELECT id, name, email, market, contact, status, phone, address, qbo_customer_id, qbo_realm_id
        FROM customers
        WHERE id = %s
        """,
        (customer_id,),
    ).fetchone()
    return dict(row) if row else None


def get_customer_by_qbo_id(connection, qbo_customer_id: str, realm_id: Optional[str] = None):
    """Fetch a single customer record by QuickBooks Customer ID and optional Realm ID."""
    if realm_id:
        row = connection.execute(
            """
            SELECT id, name, email, market, contact, status, phone, address, qbo_customer_id, qbo_realm_id
            FROM customers
            WHERE qbo_customer_id = %s AND qbo_realm_id = %s
            """,
            (qbo_customer_id, realm_id),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT id, name, email, market, contact, status, phone, address, qbo_customer_id, qbo_realm_id
            FROM customers
            WHERE qbo_customer_id = %s
            """,
            (qbo_customer_id,),
        ).fetchone()
    return dict(row) if row else None


def get_product_by_id(connection, product_id: str):
    """Fetch a single product record by AquaFoods ID."""
    row = connection.execute(
        """
        SELECT id, name, unit, price, category, specification, currency, market,
               updated, history, qbo_item_id, qbo_realm_id
        FROM products
        WHERE id = %s
        """,
        (product_id,),
    ).fetchone()
    return dict(row) if row else None


def update_product_qbo_mapping(
    connection,
    product_id: str,
    qbo_item_id: Optional[str] = None,
    qbo_realm_id: Optional[str] = None,
) -> bool:
    """Update QuickBooks Item ID and Realm ID for an AquaFoods product."""
    if (qbo_item_id is None) != (qbo_realm_id is None):
        raise ValueError("qbo_item_id and qbo_realm_id must both be populated or both be None.")

    cursor = connection.execute(
        """
        UPDATE products
        SET
            qbo_item_id = %s,
            qbo_realm_id = %s
        WHERE id = %s
        """,
        (qbo_item_id, qbo_realm_id, product_id),
    )
    return bool(cursor.rowcount and cursor.rowcount > 0)


# ============================================================
# SAVE PRODUCTS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_products(connection, products):
    for item in products:
        history_val = item.get('history') or []
        if isinstance(history_val, str):
            history = history_val
        else:
            history = json.dumps(
                history_val,
                ensure_ascii=False,
            )

        connection.execute(
            """
            INSERT INTO products
                (
                    id,
                    name,
                    unit,
                    price,
                    category,
                    specification,
                    currency,
                    market,
                    updated,
                    history,
                    qbo_item_id,
                    qbo_realm_id
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                unit = EXCLUDED.unit,
                price = EXCLUDED.price,
                category = EXCLUDED.category,
                specification = EXCLUDED.specification,
                currency = EXCLUDED.currency,
                market = COALESCE(EXCLUDED.market, products.market),
                updated = EXCLUDED.updated,
                history = EXCLUDED.history,
                qbo_item_id = COALESCE(EXCLUDED.qbo_item_id, products.qbo_item_id),
                qbo_realm_id = COALESCE(EXCLUDED.qbo_realm_id, products.qbo_realm_id)
            """,
            (
                item.get('id'),
                item.get('name'),
                item.get('unit'),
                item.get('price'),
                item.get('category'),
                item.get('specification'),
                item.get('currency'),
                item.get('market'),
                item.get('updated'),
                history,
                item.get('qbo_item_id'),
                item.get('qbo_realm_id'),
            ),
        )


# ============================================================
# SAVE INVENTORY (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_inventory(connection, inventory):
    for item in inventory:
        connection.execute(
            """
            INSERT INTO inventory
                (
                    id,
                    warehouse_id,
                    product_id,
                    quantity,
                    reserved,
                    reorder_level,
                    unit,
                    lot_number,
                    pallet_number,
                    storage_location
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                warehouse_id = EXCLUDED.warehouse_id,
                product_id = EXCLUDED.product_id,
                quantity = EXCLUDED.quantity,
                reserved = EXCLUDED.reserved,
                reorder_level = EXCLUDED.reorder_level,
                unit = EXCLUDED.unit,
                lot_number = EXCLUDED.lot_number,
                pallet_number = EXCLUDED.pallet_number,
                storage_location = EXCLUDED.storage_location
            """,
            (
                item.get('id'),
                item.get('warehouse_id'),
                item.get('product_id'),
                item.get('quantity'),
                item.get('reserved'),
                item.get('reorder_level'),
                item.get('unit'),
                item.get('lot_number'),
                item.get('pallet_number'),
                item.get('storage_location'),
            ),
        )


# ============================================================
# SAVE WAREHOUSES (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_warehouses(connection, warehouses):
    for item in warehouses:
        connection.execute(
            """
            INSERT INTO warehouses
                (id, name, manager, capacity, location)
            VALUES
                (%s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                manager = EXCLUDED.manager,
                capacity = EXCLUDED.capacity,
                location = EXCLUDED.location
            """,
            (
                item.get('id'),
                item.get('name'),
                item.get('manager'),
                item.get('capacity'),
                item.get('location'),
            ),
        )


# ============================================================
# SAVE ORDERS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_orders(connection, orders):
    for item in orders:
        history = item.get('status_history', [])
        if not isinstance(history, str):
            history_str = json.dumps(history, ensure_ascii=False)
        else:
            history_str = history

        connection.execute(
            """
            INSERT INTO orders
                (
                    id,
                    date,
                    unit,
                    price,
                    total,
                    status,
                    product,
                    customer,
                    quantity,
                    warehouse,
                    product_id,
                    customer_id,
                    warehouse_id,
                    specification,
                    created_by,
                    rejection_reason,
                    status_history,
                    invoice_id,
                    approved_by,
                    approved_at,
                    rejected_by,
                    rejected_at,
                    qbo_invoice_id
                )
            VALUES
                (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s
                )
            ON CONFLICT (id) DO UPDATE SET
                date = EXCLUDED.date,
                unit = EXCLUDED.unit,
                price = EXCLUDED.price,
                total = EXCLUDED.total,
                status = EXCLUDED.status,
                product = EXCLUDED.product,
                customer = EXCLUDED.customer,
                quantity = EXCLUDED.quantity,
                warehouse = EXCLUDED.warehouse,
                product_id = EXCLUDED.product_id,
                customer_id = EXCLUDED.customer_id,
                warehouse_id = EXCLUDED.warehouse_id,
                specification = EXCLUDED.specification,
                created_by = COALESCE(EXCLUDED.created_by, orders.created_by),
                rejection_reason = EXCLUDED.rejection_reason,
                status_history = EXCLUDED.status_history,
                invoice_id = COALESCE(EXCLUDED.invoice_id, orders.invoice_id),
                approved_by = COALESCE(EXCLUDED.approved_by, orders.approved_by),
                approved_at = COALESCE(EXCLUDED.approved_at, orders.approved_at),
                rejected_by = COALESCE(EXCLUDED.rejected_by, orders.rejected_by),
                rejected_at = COALESCE(EXCLUDED.rejected_at, orders.rejected_at),
                qbo_invoice_id = COALESCE(EXCLUDED.qbo_invoice_id, orders.qbo_invoice_id),
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                item.get('id'),
                item.get('date'),
                item.get('unit'),
                item.get('price'),
                item.get('total'),
                item.get('status'),
                item.get('product'),
                item.get('customer'),
                item.get('quantity'),
                item.get('warehouse'),
                item.get('product_id'),
                item.get('customer_id'),
                item.get('warehouse_id'),
                item.get('specification'),
                item.get('created_by'),
                item.get('rejection_reason'),
                history_str,
                item.get('invoice_id'),
                item.get('approved_by'),
                item.get('approved_at'),
                item.get('rejected_by'),
                item.get('rejected_at'),
                item.get('qbo_invoice_id'),
            ),
        )


# ============================================================
# SAVE SHIPMENTS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_shipments(connection, shipments):
    for item in shipments:
        events_val = item.get('events') or []
        if isinstance(events_val, str):
            events = events_val
        else:
            events = json.dumps(
                events_val,
                ensure_ascii=False,
            )

        connection.execute(
            """
            INSERT INTO shipments
                (
                    id,
                    eta,
                    events,
                    status,
                    carrier,
                    customer,
                    order_id,
                    warehouse,
                    warehouse_id,
                    tracking_number,
                    created_by
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                eta = EXCLUDED.eta,
                events = EXCLUDED.events,
                status = EXCLUDED.status,
                carrier = EXCLUDED.carrier,
                customer = EXCLUDED.customer,
                order_id = EXCLUDED.order_id,
                warehouse = EXCLUDED.warehouse,
                warehouse_id = COALESCE(EXCLUDED.warehouse_id, shipments.warehouse_id),
                tracking_number = EXCLUDED.tracking_number,
                created_by = COALESCE(EXCLUDED.created_by, shipments.created_by),
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                item.get('id'),
                item.get('eta'),
                events,
                item.get('status'),
                item.get('carrier'),
                item.get('customer'),
                item.get('order_id'),
                item.get('warehouse'),
                item.get('warehouse_id'),
                item.get('tracking_number'),
                item.get('created_by'),
            ),
        )


# ============================================================
# SAVE ACCOUNTS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_accounts(connection, accounts):
    for item in accounts:
        connection.execute(
            """
            INSERT INTO accounts
                (
                    id,
                    paid,
                    status,
                    balance,
                    customer,
                    invoiced,
                    customer_id,
                    credit_limit
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                paid = EXCLUDED.paid,
                status = EXCLUDED.status,
                balance = EXCLUDED.balance,
                customer = EXCLUDED.customer,
                invoiced = EXCLUDED.invoiced,
                customer_id = EXCLUDED.customer_id,
                credit_limit = EXCLUDED.credit_limit,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                item.get('id'),
                item.get('paid'),
                item.get('status'),
                item.get('balance'),
                item.get('customer'),
                item.get('invoiced'),
                item.get('customer_id'),
                item.get('credit_limit'),
            ),
        )


# ============================================================
# SAVE PAYMENTS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_payments(connection, payments):
    for item in payments:
        connection.execute(
            """
            INSERT INTO payments
                (
                    id,
                    date,
                    amount,
                    method,
                    status,
                    customer,
                    customer_id,
                    reference,
                    account_id,
                    invoice_id,
                    created_by,
                    qbo_payment_id,
                    qbo_realm_id,
                    qbo_sync_token,
                    source,
                    unapplied_amount,
                    is_voided,
                    is_deleted,
                    synced_at
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                date = EXCLUDED.date,
                amount = EXCLUDED.amount,
                method = EXCLUDED.method,
                status = EXCLUDED.status,
                customer = EXCLUDED.customer,
                customer_id = COALESCE(EXCLUDED.customer_id, payments.customer_id),
                reference = EXCLUDED.reference,
                account_id = EXCLUDED.account_id,
                invoice_id = COALESCE(EXCLUDED.invoice_id, payments.invoice_id),
                created_by = COALESCE(EXCLUDED.created_by, payments.created_by),
                qbo_payment_id = COALESCE(EXCLUDED.qbo_payment_id, payments.qbo_payment_id),
                qbo_realm_id = COALESCE(EXCLUDED.qbo_realm_id, payments.qbo_realm_id),
                qbo_sync_token = COALESCE(EXCLUDED.qbo_sync_token, payments.qbo_sync_token),
                source = COALESCE(EXCLUDED.source, payments.source),
                unapplied_amount = COALESCE(EXCLUDED.unapplied_amount, payments.unapplied_amount),
                is_voided = COALESCE(EXCLUDED.is_voided, payments.is_voided),
                is_deleted = COALESCE(EXCLUDED.is_deleted, payments.is_deleted),
                synced_at = COALESCE(EXCLUDED.synced_at, payments.synced_at),
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                item.get('id'),
                item.get('date'),
                item.get('amount'),
                item.get('method'),
                item.get('status'),
                item.get('customer'),
                item.get('customer_id'),
                item.get('reference'),
                item.get('account_id'),
                item.get('invoice_id'),
                item.get('created_by'),
                item.get('qbo_payment_id'),
                item.get('qbo_realm_id'),
                item.get('qbo_sync_token'),
                item.get('source', 'LOCAL'),
                item.get('unapplied_amount', 0),
                bool(item.get('is_voided', False)),
                bool(item.get('is_deleted', False)),
                item.get('synced_at'),
            ),
        )


# ============================================================
# SAVE ATTACHMENTS (TARGETED UPSERT, NO DELETE-ALL)
# ============================================================

def _save_attachments(connection, attachments):
    for item in attachments:
        connection.execute(
            """
            INSERT INTO attachments
                (
                    id,
                    name,
                    size,
                    type,
                    customer,
                    order_id,
                    uploaded,
                    file_name,
                    file_path,
                    category
                )
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                size = EXCLUDED.size,
                type = EXCLUDED.type,
                customer = EXCLUDED.customer,
                order_id = EXCLUDED.order_id,
                uploaded = EXCLUDED.uploaded,
                file_name = EXCLUDED.file_name,
                file_path = COALESCE(EXCLUDED.file_path, attachments.file_path),
                category = COALESCE(EXCLUDED.category, attachments.category)
            """,
            (
                item.get('id'),
                item.get('name'),
                item.get('size'),
                item.get('type'),
                item.get('customer'),
                item.get('order_id'),
                item.get('uploaded'),
                item.get('file_name'),
                item.get('file_path'),
                item.get('category', 'CUSTOMER_DOC'),
            ),
        )


# ============================================================
# SAVE ALL MASTER DATA
# ============================================================

def save_master_data(config, data):
    connection = connect(config)

    try:
        _save_customers(connection, data.get('customers', []))
        _save_products(connection, data.get('products', []))
        _save_inventory(connection, data.get('inventory', []))
        _save_warehouses(connection, data.get('warehouses', []))
        _save_orders(connection, data.get('orders', []))
        _save_shipments(connection, data.get('shipments', []))
        _save_accounts(connection, data.get('accounts', []))
        _save_payments(connection, data.get('payments', []))
        _save_attachments(connection, data.get('attachments', []))
        if 'notifications' in data and data['notifications'] is not None:
            _save_notifications(connection, data.get('notifications', []))

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()
