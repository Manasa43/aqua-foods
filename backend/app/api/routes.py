import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request, g
from flask_cors import CORS

from .error_handlers import register_error_handlers
from ..database.connection import connect, connect_direct, ensure_schema, close_pool, get_pool_status
from ..database.repository import (
    load_master_data as repository_load_master_data,
    save_master_data as repository_save_master_data,
    create_notification,
    mark_notification_read,
    mark_order_notifications_read,
    _load_customers,
    _load_products,
    _load_warehouses,
    _load_attachments,
    _load_orders,
    _load_inventory,
    _load_invoices,
    _load_inventory_movements,
    _load_shipments,
    _load_accounts,
    _load_payments,
    get_invoice_by_id,
)
from ..schemas.orders import OrderValidationError, parse_order_values
from ..services.auth import get_authenticated_user, require_auth, require_role
from ..services.inventory import available_quantity, find_stock, release, reserve
from ..services.order_workflow import (
    WorkflowError,
    approve_order_transaction,
    create_order_transaction,
    delete_order_transaction,
    reject_order_transaction,
    resubmit_order_transaction,
)
from ..services.qbo_invoice_sync import InvoiceSyncError
from ..services.qbo_outbox_worker import sync_single_invoice_on_demand
from ..services.shipment_workflow import (
    confirm_shipment_delivery_transaction,
    confirm_shipment_dispatch_transaction,
    create_shipment_transaction,
    update_shipment_transaction,
)
from ..services.orders import build_order


# ============================================================
# APPLICATION SETUP
# ============================================================

load_dotenv()

app = Flask(__name__)
register_error_handlers(app)
logger = logging.getLogger("aquafoods.api.routes")
app.config['CHAT_DATA_ACCESS'] = os.getenv('CHAT_DATA_ACCESS', 'shared')


@app.before_request
def set_request_id():
    incoming_id = request.headers.get("X-Request-ID", "").strip()
    if incoming_id and re.match(r"^[a-zA-Z0-9\-_]{1,64}$", incoming_id):
        g.request_id = incoming_id
    else:
        g.request_id = str(uuid.uuid4())


@app.after_request
def add_request_id_header(response):
    response.headers["X-Request-ID"] = getattr(g, "request_id", "-")
    return response

# 1. JWT Configuration Requirement
jwt_secret = os.getenv('JWT_SECRET_KEY')
if not jwt_secret or not jwt_secret.strip():
    raise RuntimeError(
        'JWT_SECRET_KEY is not configured in the environment. '
        'A secure secret key is required for token signing.'
    )
app.config['JWT_SECRET_KEY'] = jwt_secret.strip()

def configure_cors_origins(origins_str: str | None) -> list[str]:
    """
    Parse and validate allowed CORS origins.
    Wildcard '*' is strictly prohibited to prevent cross-origin credentials leakage.
    If origins_str is empty/None, falls back to explicit localhost development origins.
    """
    if origins_str and origins_str.strip():
        origins = [o.strip() for o in origins_str.split(',') if o.strip()]
        if '*' in origins:
            raise ValueError(
                "Wildcard '*' origin is strictly prohibited in CORS_ORIGINS. "
                "Explicit trusted origins must be configured."
            )
        return origins
    return [
        'http://localhost:5173',
        'http://127.0.0.1:5173',
        'http://localhost:3000',
        'http://127.0.0.1:3000',
        'http://localhost:5000',
        'http://127.0.0.1:5000',
    ]


# 2. CORS Configuration: Reject wildcard '*' entirely, require explicit origins
cors_allowed_origins = configure_cors_origins(os.getenv('CORS_ORIGINS', ''))
CORS(app, resources={r"/api/*": {"origins": cors_allowed_origins}}, supports_credentials=True)
from .auth import auth_bp
from .chat import chatbot_bp
from .quickbooks import quickbooks_bp
app.register_blueprint(auth_bp)
app.register_blueprint(chatbot_bp)
app.register_blueprint(quickbooks_bp)

app.config['DATABASE_URL'] = os.getenv('DATABASE_URL')

if not app.config['DATABASE_URL']:
    raise RuntimeError(
        'DATABASE_URL is not configured in the .env file'
    )


# ============================================================
# RUNTIME DATA
# ============================================================
# PostgreSQL is the single source of truth.
# These lists are loaded from PostgreSQL when the application starts.
# ============================================================

customers = []
products = []
orders = []
warehouses = []
inventory = []
shipments = []
accounts = []
payments = []
attachments = []
notifications = []


# ============================================================
# DATABASE HELPERS
# ============================================================

def get_connection(timeout=None):
    return connect(app.config, timeout=timeout)


def initialize_database():
    """
    Verify the PostgreSQL database and ensure the required
    PostgreSQL tables exist. Uses a direct connection for startup schema verification.
    """
    connection = connect_direct(app.config)

    try:
        ensure_schema(connection)
        connection.commit()
    finally:
        connection.close()


def load_master_data():
    return repository_load_master_data(
        app.config,
    )


def save_master_data(data):
    repository_save_master_data(
        app.config,
        data,
    )


def refresh_runtime_data():
    global customers
    global products
    global orders
    global warehouses
    global inventory
    global shipments
    global accounts
    global payments
    global attachments
    global notifications

    data = load_master_data()

    customers = data.get('customers', [])
    products = data.get('products', [])
    orders = data.get('orders', [])
    warehouses = data.get('warehouses', [])
    inventory = data.get('inventory', [])
    shipments = data.get('shipments', [])
    accounts = data.get('accounts', [])
    payments = data.get('payments', [])
    attachments = data.get('attachments', [])
    notifications = data.get('notifications', [])

    return data


def persist_runtime_data():
    """
    DEPRECATED (Phase 7.4): Blanket persistence is deprecated to prevent
    overwriting concurrently synchronized PostgreSQL rows. Use targeted
    SQL operations instead.
    """
    logger.warning("persist_runtime_data() called - blanket master data saves are deprecated.")
    save_master_data(
        {
            'customers': customers,
            'products': products,
            'orders': orders,
            'warehouses': warehouses,
            'inventory': inventory,
            'shipments': shipments,
            'accounts': accounts,
            'payments': payments,
            'attachments': attachments,
        }
    )


def sync_runtime_customer_qbo_id(customer_id, qbo_customer_id=None, qbo_realm_id=None):
    """
    Update QuickBooks mapping in the runtime in-memory customers list.
    Both fields must either be populated together or both be None.
    """
    if (qbo_customer_id is None) != (qbo_realm_id is None):
        raise ValueError("qbo_customer_id and qbo_realm_id must both be populated or both be None.")

    global customers
    for item in customers:
        if item.get('id') == customer_id:
            item['qbo_customer_id'] = qbo_customer_id
            item['qbo_realm_id'] = qbo_realm_id
            return True
    return False


def sync_runtime_product_qbo_id(product_id, qbo_item_id=None, qbo_realm_id=None):
    """
    Update QuickBooks Item mapping in the runtime in-memory products list.
    Both fields must either be populated together or both be None.
    """
    if (qbo_item_id is None) != (qbo_realm_id is None):
        raise ValueError("qbo_item_id and qbo_realm_id must both be populated or both be None.")

    global products
    for item in products:
        if item.get('id') == product_id:
            item['qbo_item_id'] = qbo_item_id
            item['qbo_realm_id'] = qbo_realm_id
            return True
    return False


# ============================================================
# INITIALIZE APPLICATION
# ============================================================

def is_production_environment() -> bool:
    """
    Check if the application is configured to run in a production environment.
    Evaluates standard environment flags (FLASK_ENV, APP_ENV, ENVIRONMENT, ENV, AQUAFOODS_ENV).
    """
    return any(
        os.getenv(var, "").strip().lower() in ("production", "prod")
        for var in ("FLASK_ENV", "APP_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV")
    )


# Automatic database migrations and pre-loading on module import
# are disabled by default to prevent startup side effects and connection errors
# during import or in production. Migrations must be executed via
# database/scripts/migrate.py.
auto_migrate_val = os.getenv("AUTO_MIGRATE", "false").strip().lower()
if auto_migrate_val in ("true", "1", "yes"):
    # 1. Reject in production
    if is_production_environment():
        error_msg = (
            "SECURITY FATAL: AUTO_MIGRATE is strictly prohibited in production environments. "
            "Automatic startup migrations can cause race conditions, schema corruption, "
            "and service downtime under concurrent application workers. "
            "Production database migrations must be executed out-of-band using "
            "database/scripts/migrate.py with verified target identity and advisory locking."
        )
        logger.critical(error_msg)
        raise RuntimeError(error_msg)

    # 2. Check configured application environments
    env_vars = ("APP_ENV", "FLASK_ENV", "ENVIRONMENT", "ENV", "AQUAFOODS_ENV")
    configured_envs = [
        (v, os.getenv(v, "").strip())
        for v in env_vars
        if os.getenv(v, "").strip()
    ]

    # Reject when environment is missing or unspecified
    if not configured_envs:
        error_msg = (
            "SECURITY FATAL: AUTO_MIGRATE is permitted only in an explicitly configured "
            "development environment (e.g. APP_ENV=development). "
            "The application environment is missing or unspecified. Startup aborted."
        )
        logger.critical(error_msg)
        raise RuntimeError(error_msg)

    # Reject when environment is unrecognized or not development
    non_dev_envs = [
        val for _, val in configured_envs
        if val.lower() not in ("development", "dev")
    ]
    if non_dev_envs:
        error_msg = (
            f"SECURITY FATAL: AUTO_MIGRATE is permitted only in an explicitly configured "
            f"development environment (e.g. APP_ENV=development). "
            f"Configured environment '{non_dev_envs[0]}' is unrecognized or not permitted for auto-migration. "
            f"Startup aborted."
        )
        logger.critical(error_msg)
        raise RuntimeError(error_msg)

    logger.info("Development AUTO_MIGRATE enabled: initializing database and refreshing runtime data...")
    initialize_database()
    refresh_runtime_data()


# ============================================================
# BASIC ROUTES
# ============================================================

@app.get('/')
def home():
    return (
        '<h1>AquaFoods Backend</h1>'
        '<h2>Backend is running successfully</h2>'
    )


@app.get('/api/health')
def health():
    now_iso = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    try:
        # Fast bounded acquisition timeout (2.0s) to prevent health check hangs under pool exhaustion
        conn = get_connection(timeout=2.0)
        try:
            # Execute inside transaction context with SET LOCAL statement_timeout
            # This ensures statement_timeout is strictly transaction-local and never leaks to pooled sockets
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = 2000")
                    cur.execute("SELECT 1")
                    row = cur.fetchone()
                    if not row:
                        raise RuntimeError("Health check query returned no rows")
        finally:
            conn.close()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return jsonify(
            {
                'status': 'ok',
                'message': 'AquaFoods backend and database are healthy',
                'database': {
                    'status': 'connected',
                    'latency_ms': latency_ms,
                },
                'timestamp': now_iso,
            }
        ), 200
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        return jsonify(
            {
                'status': 'unhealthy',
                'message': 'Database service unavailable',
                'database': {
                    'status': 'unreachable',
                },
                'timestamp': now_iso,
            }
        ), 503


@app.get('/api/about')
def about():
    return jsonify(
        {
            'company': 'AquaFoods',
            'model': (
                'Raw and processed shrimp sourcing from India '
                'to U.S. fulfillment with cold-chain supply chain distribution'
            ),
            'items': [
                'Raw shrimp',
                'Processed shrimp',
                'Custom spec packs',
            ],
            'sourcing_regions': ['Andhra Pradesh', 'Kerala', 'Tamil Nadu', 'Odisha'],
            'certifications': ['HACCP', 'US FDA', 'BRCGS', 'EIA'],
        }
    )


# ============================================================
# MASTER DATA
# ============================================================

@app.get('/api/master-data')
@require_auth
def master_data():
    current_user = get_authenticated_user()
    data = load_master_data()
    if current_user and current_user.get('role') == 'WAREHOUSE_PERSON':
        data['accounts'] = []
        data['payments'] = []
    elif current_user and current_user.get('role') == 'SALES_PERSON':
        uid = current_user.get('id')
        user_orders = [
            o for o in data.get('orders', [])
            if not o.get('created_by') or o.get('created_by') == uid
        ]
        allowed_order_ids = {o['id'] for o in user_orders}
        allowed_cust_ids = {o.get('customer_id') for o in user_orders if o.get('customer_id')}
        allowed_cust_names = {o.get('customer') for o in user_orders if o.get('customer')}

        allowed_inv_ids = {
            inv['id'] for inv in data.get('invoices', [])
            if inv.get('order_id') in allowed_order_ids
        }
        data['invoices'] = [
            inv for inv in data.get('invoices', [])
            if inv.get('order_id') in allowed_order_ids
        ]
        data['accounts'] = [
            acc for acc in data.get('accounts', [])
            if (acc.get('customer_id') and acc.get('customer_id') in allowed_cust_ids)
            or (acc.get('customer') and acc.get('customer') in allowed_cust_names)
        ]
        data['payments'] = [
            p for p in data.get('payments', [])
            if (p.get('invoice_id') and p.get('invoice_id') in allowed_inv_ids)
            or any(
                isinstance(alc, dict) and alc.get('invoice_id') in allowed_inv_ids
                for alc in (p.get('allocations') if isinstance(p.get('allocations'), list) else [])
            )
            or ((p.get('customer_id') and p.get('customer_id') in allowed_cust_ids) or (p.get('customer') and p.get('customer') in allowed_cust_names))
        ]
    return jsonify(data)


# ============================================================
# CUSTOMERS
# ============================================================

@app.get('/api/customers')
@require_auth
def get_customers():
    conn = get_connection()
    try:
        return jsonify(_load_customers(conn)), 200
    finally:
        conn.close()


@app.post('/api/customers')
@require_role('ADMIN', 'SALES_PERSON')
def create_customer():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get('name') or '').strip()
    email = str(payload.get('email') or '').strip()
    contact = str(payload.get('contact') or '').strip() or None
    phone = str(payload.get('phone') or '').strip() or None
    address = str(payload.get('address') or '').strip() or None
    status = str(payload.get('status') or 'Active').strip()

    if not name:
        return jsonify({'error': 'Customer name is required'}), 400
    if len(name) > 200:
        return jsonify({'error': 'Customer name must not exceed 200 characters'}), 400

    if not email:
        return jsonify({'error': 'Customer email is required'}), 400
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        return jsonify({'error': 'A valid email address is required'}), 400
    if len(email) > 200:
        return jsonify({'error': 'Customer email must not exceed 200 characters'}), 400

    raw_credit = payload.get('credit_limit')
    credit_limit = 50000.00
    if raw_credit is not None and str(raw_credit).strip() != '':
        try:
            credit_limit = float(raw_credit)
            if credit_limit < 0:
                return jsonify({'error': 'Credit limit must be a non-negative number'}), 400
        except (ValueError, TypeError):
            return jsonify({'error': 'Credit limit must be a valid number'}), 400

    if status not in {'Active', 'On hold', 'Inactive'}:
        status = 'Active'

    conn = get_connection()
    try:
        # Check duplicate name (case-insensitive)
        existing_name = conn.execute(
            "SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(TRIM(%s))",
            (name,)
        ).fetchone()
        if existing_name:
            return jsonify({'error': f"A customer with the name '{name}' already exists"}), 400

        # Check duplicate email (case-insensitive)
        existing_email = conn.execute(
            "SELECT id FROM customers WHERE LOWER(TRIM(email)) = LOWER(TRIM(%s))",
            (email,)
        ).fetchone()
        if existing_email:
            return jsonify({'error': f"A customer with the email '{email}' already exists"}), 400

        # Determine next sequential CUS-XXX and ACC-XXX
        all_rows = conn.execute("SELECT id FROM customers").fetchall()
        existing_nums = []
        for r in all_rows:
            cid = r['id'] if isinstance(r, dict) else r[0]
            m = re.match(r'^CUS-(\d+)$', str(cid))
            if m:
                existing_nums.append(int(m.group(1)))

        next_num = max(existing_nums, default=0) + 1
        customer_id = f"CUS-{next_num:03d}"
        account_id = f"ACC-{next_num:03d}"

        while conn.execute("SELECT 1 FROM customers WHERE id = %s", (customer_id,)).fetchone() or \
              conn.execute("SELECT 1 FROM accounts WHERE id = %s", (account_id,)).fetchone():
            next_num += 1
            customer_id = f"CUS-{next_num:03d}"
            account_id = f"ACC-{next_num:03d}"

        # Insert customer into customers table
        conn.execute(
            """
            INSERT INTO customers (id, name, email, contact, status, phone, address, qbo_customer_id, qbo_realm_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, NULL)
            """,
            (customer_id, name, email, contact, status, phone, address)
        )

        # Automatically insert linked account into accounts table
        conn.execute(
            """
            INSERT INTO accounts (id, customer, customer_id, invoiced, paid, balance, status, credit_limit, updated_at)
            VALUES (%s, %s, %s, 0.00, 0.00, 0.00, 'Cleared', %s, CURRENT_TIMESTAMP)
            """,
            (account_id, name, customer_id, credit_limit)
        )

        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify({'error': f'Failed to create customer: {str(e)}'}), 500
    finally:
        conn.close()

    refresh_runtime_data()

    new_customer = {
        'id': customer_id,
        'name': name,
        'email': email,
        'contact': contact,
        'status': status,
        'phone': phone,
        'address': address,
        'qbo_customer_id': None,
        'qbo_realm_id': None,
        'account_id': account_id,
        'credit_limit': credit_limit,
    }
    return jsonify(new_customer), 201


# ============================================================
# PRODUCTS
# ============================================================

@app.get('/api/products')
@require_auth
def get_products():
    conn = get_connection()
    try:
        return jsonify(_load_products(conn)), 200
    finally:
        conn.close()


# ============================================================
# ORDERS
# ============================================================

@app.get('/api/orders')
@require_auth
def get_orders():
    conn = get_connection()
    try:
        return jsonify(_load_orders(conn))
    finally:
        conn.close()


@app.post('/api/orders')
@require_role('ADMIN', 'SALES_PERSON')
def create_order():
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        order = create_order_transaction(conn, payload, actor_user=current_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Order could not be saved'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(order), 201


@app.patch('/api/orders/<order_id>/review')
@require_role('ADMIN')
def review_order(order_id):
    payload = request.get_json(silent=True) or {}
    decision = str(payload.get('decision', '')).lower()

    if decision not in {'approve', 'reject'}:
        return jsonify({'error': 'Decision must be approve or reject'}), 400

    admin_user = get_authenticated_user()
    conn = get_connection()
    try:
        if decision == 'approve':
            order, _invoice = approve_order_transaction(conn, order_id, actor_user=admin_user)
        else:
            reason = str(payload.get('rejection_reason') or payload.get('reason') or '').strip()
            order = reject_order_transaction(conn, order_id, reason, actor_user=admin_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Order review could not be completed'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(order), 200


@app.post('/api/orders/<order_id>/approve')
@require_role('ADMIN')
def approve_order(order_id):
    admin_user = get_authenticated_user()
    conn = get_connection()
    try:
        order, _invoice = approve_order_transaction(conn, order_id, actor_user=admin_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Order could not be approved'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(order), 200


@app.post('/api/orders/<order_id>/reject')
@require_role('ADMIN')
def reject_order(order_id):
    payload = request.get_json(silent=True) or {}
    reason = str(payload.get('rejection_reason') or payload.get('reason') or '').strip()
    admin_user = get_authenticated_user()
    conn = get_connection()
    try:
        order = reject_order_transaction(conn, order_id, reason, actor_user=admin_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Order could not be rejected'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(order), 200


@app.patch('/api/orders/<order_id>/resubmit')
@app.post('/api/orders/<order_id>/resubmit')
@require_role('ADMIN', 'SALES_PERSON')
def resubmit_order(order_id):
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        order = resubmit_order_transaction(conn, order_id, payload, actor_user=current_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Order could not be resubmitted'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(order), 200


@app.delete('/api/orders/<order_id>')
@app.post('/api/orders/<order_id>/delete')
@require_role('ADMIN', 'SALES_PERSON')
def delete_order(order_id):
    payload = request.get_json(silent=True) or {}
    reason = str(payload.get('reason') or payload.get('rejection_reason') or '').strip()
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        result = delete_order_transaction(conn, order_id, reason=reason, actor_user=current_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception as exc:
        logger.exception("Error deleting or cancelling order %s: %s", order_id, exc)
        return jsonify({'error': f'Order could not be deleted: {str(exc)}'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(result), 200



# ============================================================
# INVOICES & QUICKBOOKS SYNC
# ============================================================

def _scope_invoices_for_user(conn, all_invoices, current_user):
    if not current_user or current_user.get('role') != 'SALES_PERSON':
        return all_invoices
    user_id = current_user.get('id')
    allowed_order_ids = {
        o['id']
        for o in _load_orders(conn)
        if not o.get('created_by') or o.get('created_by') == user_id
    }
    return [inv for inv in all_invoices if inv.get('order_id') in allowed_order_ids]


@app.get('/api/invoices')
@require_auth
def get_invoices():
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        all_invoices = _load_invoices(conn)
        return jsonify(_scope_invoices_for_user(conn, all_invoices, current_user))
    finally:
        conn.close()


@app.get('/api/invoices/<invoice_id>')
@require_auth
def get_single_invoice(invoice_id):
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        inv = get_invoice_by_id(conn, invoice_id)
        if inv is None:
            return jsonify({'error': 'Invoice not found'}), 404
        scoped = _scope_invoices_for_user(conn, [inv], current_user)
        if not scoped:
            return jsonify({'error': 'Forbidden'}), 403
        return jsonify(scoped[0]), 200
    finally:
        conn.close()


@app.post('/api/invoices/<invoice_id>/sync')
@app.post('/api/invoices/<invoice_id>/retry')
@require_role('ADMIN')
def sync_invoice_endpoint(invoice_id):
    """Admin-only manual QuickBooks invoice creation and email retry endpoint."""
    conn = get_connection()
    try:
        result = sync_single_invoice_on_demand(conn, invoice_id=invoice_id)
        refresh_runtime_data()
        return jsonify({'success': True, 'data': result}), 200
    except InvoiceSyncError as err:
        return jsonify({'success': False, 'error': err.message, 'stage': err.stage}), err.status_code
    except Exception as exc:
        return jsonify({'success': False, 'error': f'Failed to synchronize invoice: {exc}'}), 500
    finally:
        conn.close()


# ============================================================
# INVENTORY
# ============================================================

@app.get('/api/inventory')
@require_auth
def get_inventory():
    conn = get_connection()
    try:
        return jsonify(_load_inventory(conn))
    finally:
        conn.close()


@app.get('/api/inventory/movements')
@require_auth
def get_inventory_movements():
    """
    Return stock transaction history (inventory_movements), optionally filtered by
    order_id, product_id, or warehouse_id. Scoped for SALES_PERSON users.
    """
    order_id = (request.args.get('order_id') or '').strip()
    product_id = (request.args.get('product_id') or '').strip()
    warehouse_id = (request.args.get('warehouse_id') or '').strip()
    current_user = get_authenticated_user()

    conn = get_connection()
    try:
        movements = _load_inventory_movements(conn, order_id=order_id or None)

        if current_user and current_user.get('role') == 'SALES_PERSON':
            uid = current_user.get('id')
            db_orders = _load_orders(conn)
            user_orders = [
                o for o in db_orders
                if not o.get('created_by') or o.get('created_by') == uid
            ]
            allowed_order_ids = {o['id'] for o in user_orders}
            movements = [
                m for m in movements
                if m.get('order_id') in allowed_order_ids
            ]

        if product_id:
            movements = [m for m in movements if m.get('product_id') == product_id]
        if warehouse_id:
            movements = [m for m in movements if m.get('warehouse_id') == warehouse_id]

        return jsonify({'movements': movements}), 200
    finally:
        conn.close()


# ============================================================
# WAREHOUSES
# ============================================================

@app.get('/api/warehouses')
@require_auth
def get_warehouses():
    conn = get_connection()
    try:
        return jsonify(_load_warehouses(conn)), 200
    finally:
        conn.close()


# ============================================================
# NOTIFICATIONS
# ============================================================

@app.get('/api/notifications')
@require_auth
def get_notifications():
    current_user = get_authenticated_user()
    if not current_user:
        return jsonify([]), 200
    from ..database.repository import _load_notifications
    conn = get_connection()
    try:
        user_notifs = _load_notifications(conn, current_user['id'])
        return jsonify(user_notifs), 200
    finally:
        conn.close()


@app.patch('/api/notifications/<notification_id>/read')
@app.post('/api/notifications/<notification_id>/read')
@require_auth
def mark_read_notification(notification_id):
    mark_notification_read(app.config, notification_id)
    for n in notifications:
        if n.get('id') == notification_id:
            n['is_read'] = True
    return jsonify({'success': True}), 200

# SHIPMENTS
# ============================================================

@app.get('/api/shipments')
@require_auth
def get_shipments():
    conn = get_connection()
    try:
        return jsonify(_load_shipments(conn)), 200
    finally:
        conn.close()


@app.get('/api/shipments/<shipment_id>')
@require_auth
def get_shipment_by_id(shipment_id):
    conn = get_connection()
    try:
        shipment = next(
            (s for s in _load_shipments(conn) if s['id'] == shipment_id),
            None,
        )
        if shipment is None:
            return jsonify({'error': 'Shipment not found'}), 404
        return jsonify(shipment), 200
    finally:
        conn.close()


@app.post('/api/shipments')
@require_role('WAREHOUSE_PERSON')
def create_shipment():
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        shipment = create_shipment_transaction(conn, payload, actor_user=current_user)
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Shipment could not be created'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(shipment), 201


@app.patch('/api/shipments/<shipment_id>')
@require_role('WAREHOUSE_PERSON')
def update_shipment(shipment_id):
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        shipment = update_shipment_transaction(
            conn, shipment_id, payload, actor_user=current_user
        )
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Shipment could not be updated'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(shipment), 200


@app.post('/api/shipments/<shipment_id>/advance')
@require_role('WAREHOUSE_PERSON')
def advance_shipment(shipment_id):
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        shipment = update_shipment_transaction(
            conn,
            shipment_id,
            payload,
            actor_user=current_user,
            advance_only=True,
        )
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Shipment stage could not be advanced'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(shipment), 200


@app.post('/api/shipments/<shipment_id>/dispatch')
@require_role('WAREHOUSE_PERSON')
def dispatch_shipment(shipment_id):
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        shipment = confirm_shipment_dispatch_transaction(
            conn,
            shipment_id,
            payload,
            actor_user=current_user,
        )
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Shipment dispatch could not be confirmed'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(shipment), 200


@app.post('/api/shipments/<shipment_id>/deliver')
@require_role('WAREHOUSE_PERSON')
def deliver_shipment(shipment_id):
    payload = request.get_json(silent=True) or {}
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        shipment = confirm_shipment_delivery_transaction(
            conn,
            shipment_id,
            payload,
            actor_user=current_user,
        )
    except WorkflowError as error:
        return jsonify({'error': error.message}), error.status_code
    except Exception:
        return jsonify({'error': 'Shipment delivery could not be confirmed'}), 500
    finally:
        conn.close()

    refresh_runtime_data()
    return jsonify(shipment), 200


# ============================================================
# ACCOUNTS
# ============================================================

def _scope_accounts_for_user(conn, all_accounts, current_user):
    if not current_user or current_user.get('role') != 'SALES_PERSON':
        return all_accounts
    uid = current_user.get('id')
    user_orders = [
        o for o in _load_orders(conn)
        if not o.get('created_by') or o.get('created_by') == uid
    ]
    allowed_cust_ids = {o.get('customer_id') for o in user_orders if o.get('customer_id')}
    allowed_cust_names = {o.get('customer') for o in user_orders if o.get('customer')}
    return [
        acc for acc in all_accounts
        if (acc.get('customer_id') and acc.get('customer_id') in allowed_cust_ids)
        or (acc.get('customer') and acc.get('customer') in allowed_cust_names)
    ]


@app.get('/api/accounts')
@require_role('ADMIN', 'SALES_PERSON')
def get_accounts():
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        all_accounts = _load_accounts(conn)
        return jsonify(_scope_accounts_for_user(conn, all_accounts, current_user)), 200
    finally:
        conn.close()


@app.get('/api/accounts/<account_id>')
@require_role('ADMIN', 'SALES_PERSON')
def get_account_by_id(account_id):
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        db_accounts = _load_accounts(conn)
        account = next(
            (item for item in db_accounts if item['id'] == account_id),
            None,
        )
        if account is None:
            return jsonify({'error': 'Account not found'}), 404

        scoped = _scope_accounts_for_user(conn, [account], current_user)
        if not scoped:
            return jsonify({'error': 'Forbidden: You do not have access to this customer account.'}), 403

        order_id = account.get('order_id')
        if not order_id:
            db_orders = _load_orders(conn)
            customer_orders = [
                o for o in db_orders
                if (o.get('customer_id') == account.get('customer_id') or o.get('customer') == account.get('customer'))
            ]
            approved_orders = [o for o in customer_orders if o.get('status') == 'Approved']
            order_id = approved_orders[0]['id'] if approved_orders else (customer_orders[0]['id'] if customer_orders else 'N/A')

        return jsonify({
            'id': account['id'],
            'customer': account['customer'],
            'customer_id': account.get('customer_id'),
            'balance': float(account.get('balance', 0)),
            'invoiced': float(account.get('invoiced', 0)),
            'paid': float(account.get('paid', 0)),
            'credit_limit': float(account.get('credit_limit', 0)),
            'status': account.get('status', 'Payment due'),
            'order_id': order_id,
        }), 200
    finally:
        conn.close()


# ============================================================
# PAYMENTS
# ============================================================

@app.get('/api/payments')
@require_role('ADMIN', 'SALES_PERSON')
def get_payments():
    conn = get_connection()
    try:
        all_payments = _load_payments(conn)
        current_user = get_authenticated_user()
        if current_user and current_user.get('role') == 'SALES_PERSON':
            uid = current_user.get('id')
            user_orders = [
                o for o in _load_orders(conn)
                if not o.get('created_by') or o.get('created_by') == uid
            ]
            user_order_ids = {o['id'] for o in user_orders}
            user_cust_ids = {o.get('customer_id') for o in user_orders if o.get('customer_id')}
            user_cust_names = {o.get('customer') for o in user_orders if o.get('customer')}

            user_invoices = {
                inv['id'] for inv in _load_invoices(conn)
                if inv.get('order_id') in user_order_ids
            }
            scoped_payments = []
            for p in all_payments:
                if p.get('invoice_id') and p.get('invoice_id') in user_invoices:
                    scoped_payments.append(p)
                elif any(
                    isinstance(alc, dict) and alc.get('invoice_id') in user_invoices
                    for alc in (p.get('allocations') if isinstance(p.get('allocations'), list) else [])
                ):
                    scoped_payments.append(p)
                elif (p.get('customer_id') and p.get('customer_id') in user_cust_ids) or \
                     (p.get('customer') and p.get('customer') in user_cust_names):
                    scoped_payments.append(p)
            return jsonify(scoped_payments), 200
        return jsonify(all_payments), 200
    finally:
        conn.close()


@app.post('/api/accounts/<account_id>/payments')
@require_role('ADMIN')
def record_payment(account_id):
    """
    Phase 5: Restrict unverified manual payment creation.
    Payments must originate from QuickBooks and synchronize via QuickBooks Online integration.
    """
    return jsonify({
        'error': 'Manual payment entry is restricted. Payments must originate in QuickBooks Online and synchronize via the QuickBooks integration.',
        'status': 'restricted',
    }), 400



# ============================================================
# ATTACHMENTS
# ============================================================

@app.get('/api/attachments')
@require_auth
def get_attachments():
    conn = get_connection()
    try:
        return jsonify(_load_attachments(conn)), 200
    finally:
        conn.close()


@app.get('/api/orders/<order_id>/details')
@require_auth
def order_details(order_id):
    current_user = get_authenticated_user()
    conn = get_connection()
    try:
        db_orders = _load_orders(conn)
        order = next((item for item in db_orders if item['id'] == order_id), None)
        if order is None:
            return jsonify({'error': 'Order not found'}), 404

        # Enforce SALES_PERSON customer assignment
        if current_user and current_user.get('role') == 'SALES_PERSON':
            uid = current_user.get('id')
            user_orders = [
                o for o in db_orders
                if o.get('created_by') == uid
            ]
            assigned_customer_ids = {o['customer_id'] for o in user_orders if o.get('customer_id')}

            is_owner = (order.get('created_by') == uid)
            is_assigned_customer = (order.get('customer_id') in assigned_customer_ids)
            if not is_owner and not is_assigned_customer:
                return jsonify({'error': 'Forbidden: You do not have access to this order.'}), 403

        order_invoices = [
            inv for inv in _load_invoices(conn) if inv.get('order_id') == order_id
        ]
        order_movements = [
            mov
            for mov in _load_inventory_movements(conn)
            if mov.get('order_id') == order_id
        ]
        order_shipments = [
            shp for shp in _load_shipments(conn) if shp.get('order_id') == order_id
        ]
        order_attachments = [
            item
            for item in _load_attachments(conn)
            if item['order_id'] == order_id
        ]
    finally:
        conn.close()

    return jsonify(
        {
            'order': order,
            'invoice': order_invoices[0] if order_invoices else None,
            'inventory_movements': order_movements,
            'shipments': order_shipments,
            'attachments': order_attachments,
        }
    )


@app.post('/api/orders/<order_id>/attachments')
@require_role('ADMIN', 'SALES_PERSON')
def add_attachment(order_id):
    payload = request.get_json(silent=True) or {}

    file_name = str(
        payload.get('file_name', '')
    ).strip()

    if not file_name:
        return jsonify(
            {
                'error': 'A file name is required'
            }
        ), 400

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, customer FROM orders WHERE id = %s", (order_id,))
            order_row = cur.fetchone()
            if not order_row:
                conn.rollback()
                return jsonify({'error': 'Order not found'}), 404

            customer_name = order_row['customer'] if isinstance(order_row, dict) else order_row[1]

            cur.execute("SELECT COUNT(*) AS cnt FROM attachments")
            count_row = cur.fetchone()
            count_val = count_row['cnt'] if isinstance(count_row, dict) else (count_row[0] if count_row else 0)
            doc_num = int(count_val or 0) + 1
            doc_id = f'DOC-{doc_num:03d}'
            cur.execute("SELECT id FROM attachments WHERE id = %s", (doc_id,))
            if cur.fetchone():
                doc_id = f'DOC-{int(time.time() * 1000) % 1000000:06d}'

            uploaded_date = datetime.now(timezone.utc).date().isoformat()
            name_val = str(payload.get('name', file_name)).strip() or file_name
            type_val = str(payload.get('type', 'Order document')).strip()
            size_val = str(payload.get('size', 'Unknown'))
            category_val = str(payload.get('category', 'Order document')).strip()

            cur.execute(
                """
                INSERT INTO attachments (
                    id, name, size, type, customer, order_id, uploaded, file_name, file_path, category
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (doc_id, name_val, size_val, type_val, customer_name, order_id, uploaded_date, file_name, None, category_val),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.error("Failed to insert attachment for order %s: %s", order_id, exc)
        return jsonify({'error': 'Failed to save attachment'}), 500
    finally:
        conn.close()

    attachment = {
        'id': doc_id,
        'order_id': order_id,
        'customer': customer_name,
        'name': name_val,
        'type': type_val,
        'file_name': file_name,
        'uploaded': uploaded_date,
        'size': size_val,
    }

    attachments.insert(0, attachment)
    return jsonify(attachment), 201


# ============================================================
# PRODUCT PRICE HISTORY
# ============================================================

@app.get('/api/products/<product_id>/price-history')
@require_auth
def price_history(product_id):
    conn = get_connection()
    try:
        db_products = _load_products(conn)
        product = next(
            (
                item
                for item in db_products
                if item['id'] == product_id
            ),
            None,
        )

        if product is None:
            return jsonify(
                {
                    'error': 'Product not found'
                }
            ), 404

        return jsonify(
            {
                'product': product['name'],
                'history': product.get('history', []),
            }
        ), 200
    finally:
        conn.close()


# ============================================================
# UPDATE PRODUCT PRICE
# ============================================================

@app.put('/api/products/<product_id>/price')
@require_role('ADMIN')
def update_price(product_id):
    conn_check = get_connection()
    try:
        db_products = _load_products(conn_check)
        product = next(
            (
                item
                for item in db_products
                if item['id'] == product_id
            ),
            None,
        )
    finally:
        conn_check.close()

    if product is None:
        return jsonify(
            {
                'error': 'Product not found'
            }
        ), 404

    payload = request.get_json(silent=True) or {}

    try:
        new_price = round(
            float(payload['price']),
            2,
        )
    except (KeyError, TypeError, ValueError):
        return jsonify(
            {
                'error': 'A valid price is required'
            }
        ), 400

    if new_price <= 0:
        return jsonify(
            {
                'error': 'Price must be greater than zero'
            }
        ), 400

    reason = (
        str(
            payload.get(
                'reason',
                '',
            )
        ).strip()
        or 'Market condition update'
    )

    existing_market = product.get('market') or ''
    market = (
        str(payload['market']).strip()
        if 'market' in payload and payload['market'] is not None
        else existing_market
    )

    today = datetime.now(
        timezone.utc
    ).date().isoformat()

    new_history_entry = {
        'date': today,
        'price': new_price,
        'reason': reason,
    }

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT history FROM products WHERE id = %s",
                (product_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return jsonify({'error': 'Product not found'}), 404

            db_history = row['history'] if isinstance(row, dict) else row[0]
            if isinstance(db_history, str):
                try:
                    db_history = json.loads(db_history)
                except (TypeError, ValueError):
                    db_history = []
            elif db_history is None:
                db_history = []

            updated_history = [new_history_entry] + list(db_history)
            history_json = json.dumps(updated_history, ensure_ascii=False)

            cur.execute(
                """
                UPDATE products
                SET price = %s, market = %s, updated = %s, history = %s
                WHERE id = %s
                """,
                (new_price, market, today, history_json, product_id),
            )
            if cur.rowcount != 1:
                conn.rollback()
                logger.warning(
                    "Targeted product price update failed: rowcount was %s for product %s",
                    cur.rowcount,
                    product_id,
                )
                return jsonify({'error': 'Product not found'}), 404

        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.error("Failed to update product %s price: %s", product_id, exc)
        return jsonify({'error': 'Failed to update product price'}), 500
    finally:
        conn.close()

    # Mutate in-memory state ONLY after successful database commit
    product['price'] = new_price
    product['market'] = market
    product['updated'] = today
    if 'history' not in product or not isinstance(product['history'], list):
        product['history'] = []
    product['history'].insert(0, new_history_entry)

    for p in products:
        if p.get('id') == product_id:
            p['price'] = new_price
            p['market'] = market
            p['updated'] = today
            if 'history' not in p or not isinstance(p['history'], list):
                p['history'] = []
            p['history'].insert(0, new_history_entry)
            break

    return jsonify(product)

