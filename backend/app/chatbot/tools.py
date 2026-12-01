"""Read-only retrieval. Permissions must originate in trusted server middleware."""
import os
from decimal import Decimal
from ..database.repository import load_master_data
from .security import sanitize_business_data

DOMAINS = {'warehouses', 'inventory', 'products', 'orders', 'shipments', 'customers',
           'payments', 'accounts', 'attachments'}


def enrich_inventory_context(data):
    """Join only already-authorized rows and total stock separately for each unit."""
    warehouses = {str(row['id']): row for row in data.get('warehouses', [])}
    products = {str(row['id']): row for row in data.get('products', [])}
    totals = {}
    low_stock = []
    for row in data.get('inventory', []):
        warehouse = warehouses.get(str(row.get('warehouse_id')))
        product = products.get(str(row.get('product_id')))
        if warehouse:
            row['warehouse_name'] = warehouse.get('name')
            row['warehouse_location'] = warehouse.get('location')
        if product:
            row['product_name'] = product.get('name')
        quantity = Decimal(str(row.get('quantity') or 0))
        reserved = max(Decimal(0), Decimal(str(row.get('reserved') or 0)))
        avail = max(Decimal(0), quantity - reserved)
        row['quantity'] = round(float(quantity), 2)
        row['reserved'] = round(float(reserved), 2)
        row['available'] = round(float(avail), 2)
        unit = row.get('unit') or (product or {}).get('unit') or 'unspecified'
        row['unit'] = unit
        reorder = round(float(row.get('reorder_level') or 0), 2)
        is_low = float(avail) <= reorder
        row['is_low_stock'] = is_low
        if is_low and (row.get('product_name') or row.get('warehouse_name')):
            low_stock.append({
                'product_name': row.get('product_name', 'Unknown product'),
                'warehouse_name': row.get('warehouse_name', 'Unknown warehouse'),
                'available': round(float(avail), 2),
                'reorder_level': reorder,
                'unit': unit,
            })
        if warehouse:
            key = (str(row['warehouse_id']), unit)
            total = totals.setdefault(key, {'quantity': Decimal(0), 'reserved': Decimal(0)})
            total['quantity'] += quantity
            total['reserved'] += reserved
    if 'inventory' in data:
        data['warehouse_stock_totals'] = [
            {'warehouse_id': warehouse_id, 'warehouse_name': warehouses[warehouse_id].get('name'),
             'unit': unit, 'on_hand': round(float(total['quantity']), 2),
             'reserved': max(0.0, round(float(total['reserved']), 2)),
             'available': max(0.0, round(float(total['quantity'] - total['reserved']), 2)),
             'scope': 'Totals of the inventory records authorized for this request'}
            for (warehouse_id, unit), total in totals.items()
        ]
        data['low_stock_alerts'] = low_stock
    return data


def enrich_business_context(data):
    """Expose relationships and summaries without expanding authorized access."""
    enrich_inventory_context(data)
    indexes = {domain: {str(row['id']): row for row in data.get(domain, [])}
               for domain in DOMAINS}
    relations = {
        'orders': [('customer_id', 'customers', 'customer_name'),
                   ('product_id', 'products', 'product_name'),
                   ('warehouse_id', 'warehouses', 'warehouse_name')],
        'accounts': [('customer_id', 'customers', 'customer_name')],
    }
    for domain, links in relations.items():
        for row in data.get(domain, []):
            for foreign_key, target, label in links:
                related = indexes[target].get(str(row.get(foreign_key)))
                if related and related.get('name'):
                    row[label] = related['name']
    for order in data.get('orders', []):
        order['shipment_ids'] = [row['id'] for row in data.get('shipments', [])
                                 if str(row.get('order_id')) == str(order['id'])]
        order['attachment_ids'] = [row['id'] for row in data.get('attachments', [])
                                   if str(row.get('order_id')) == str(order['id'])]
    for account in data.get('accounts', []):
        account['payment_ids'] = [row['id'] for row in data.get('payments', [])
                                  if str(row.get('account_id')) == str(account['id'])]
    summaries = {}
    for domain in DOMAINS.intersection(data):
        statuses = {}
        for row in data[domain]:
            if row.get('status'):
                status = str(row['status'])
                statuses[status] = statuses.get(status, 0) + 1
        summaries[domain] = {'record_count': len(data[domain]), 'counts_by_status': statuses}
    data['record_summaries'] = summaries
    accounts = data.get('accounts', [])
    if accounts:
        data['financial_summary'] = {
            'total_invoiced': round(sum(float(a.get('invoiced') or 0) for a in accounts), 2),
            'total_paid': round(sum(float(a.get('paid') or 0) for a in accounts), 2),
            'total_balance_due': round(sum(float(a.get('balance') or 0) for a in accounts), 2),
        }
    return data


INTENT_DOMAIN_MAP = {
    'warehouse_information': {'warehouses', 'inventory'},
    'inventory_query': {'inventory', 'warehouses', 'products'},
    'order_status': {'orders', 'products', 'warehouses', 'shipments'},
    'shipment_tracking': {'shipments', 'orders'},
    'customer_information': {'customers'},
    'product_information': {'products'},
    'payment_status': {'payments', 'accounts', 'customers'},
    'sales_summary': {'orders', 'products', 'customers', 'accounts'},
    'company_information': set(),
    'conversation': set(),
}


def get_authorized_data(config, user_context, intent=None, entities=None):
    """
    Retrieve authorized business data with strict data minimization.
    Only domains relevant to the identified intent are retrieved.
    Full domain snapshot is only returned if intent is None (e.g. in test suites).
    """
    if user_context and user_context.get('authenticated') is False:
        return {}

    target_domains = DOMAINS
    if intent in INTENT_DOMAIN_MAP:
        target_domains = INTENT_DOMAIN_MAP[intent]
        if not target_domains:
            return {}

    is_shared = bool(user_context and user_context.get('shared_application_access') is True)
    grants = (user_context or {}).get('record_ids', {}) if not is_shared else {}

    if not is_shared:
        if not user_context or user_context.get('authenticated') is not True:
            return {}
        if not isinstance(grants, dict) or not any(grants.get(d) for d in target_domains):
            return {}

    cfg = dict(config or {})
    if not cfg.get('DATABASE_URL'):
        cfg['DATABASE_URL'] = os.getenv('DATABASE_URL')
    snapshot = load_master_data(cfg)
    selected_data = {}

    if is_shared:
        domains_to_load = target_domains
    else:
        # Strict explicit record permissions: only include domains that exist in grants
        domains_to_load = [d for d in target_domains if isinstance(grants.get(d), (list, tuple, set)) and grants[d]]

    for domain in domains_to_load:
        rows = snapshot.get(domain, [])
        if not is_shared and domain in grants:
            allowed_ids = {str(i) for i in grants[domain]}
            rows = [r for r in rows if str(r.get('id')) in allowed_ids]

        # Entity filtering for data minimization
        if entities:
            if domain == 'orders' and entities.get('order_id'):
                needle = entities['order_id'].upper()
                rows = [r for r in rows if needle in str(r.get('id', '')).upper() or needle in str(r.get('order_number', '')).upper()]
            elif domain == 'shipments' and entities.get('shipment_id'):
                needle = entities['shipment_id'].upper()
                rows = [r for r in rows if needle in str(r.get('id', '')).upper() or needle in str(r.get('tracking_number', '')).upper()]
            elif domain == 'warehouses' and entities.get('warehouse_name'):
                needle = entities['warehouse_name'].lower()
                matching_wh = [r for r in rows if needle in str(r.get('name', '')).lower() or needle in str(r.get('location', '')).lower() or needle in str(r.get('id', '')).lower()]
                if matching_wh:
                    rows = matching_wh

        selected_data[domain] = rows

    return enrich_business_context(sanitize_business_data(selected_data))


def _get_live_shared_data(user_context=None, domains=None):
    """Retrieve sanitized shared business data from live database with authorization check."""
    if user_context and user_context.get('authenticated') is False:
        return {}
    ctx = user_context if user_context else {'shared_application_access': True}
    cfg = {'DATABASE_URL': os.getenv('DATABASE_URL')}
    return get_authorized_data(cfg, ctx) or {}


def get_warehouses(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    whs = _get_live_shared_data(user_context).get('warehouses', [])
    return whs[:max_results]


def get_warehouse_details(name_or_id, user_context=None):
    if not name_or_id or not isinstance(name_or_id, (str, int)):
        return None
    needle = str(name_or_id).strip()[:100].lower()
    if not needle:
        return None
    data = _get_live_shared_data(user_context)
    wh = next((w for w in data.get('warehouses', [])
               if needle in str(w.get('name', '')).lower() or needle in str(w.get('id', '')).lower() or needle in str(w.get('location', '')).lower()), None)
    if not wh:
        return None
    details = dict(wh)
    details['inventory'] = [i for i in data.get('inventory', []) if str(i.get('warehouse_id')) == str(wh.get('id'))]
    return details


def get_inventory(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    inv = _get_live_shared_data(user_context).get('inventory', [])
    return inv[:max_results]


def get_inventory_by_product(name_or_id, user_context=None, max_results=50):
    if not name_or_id or not isinstance(name_or_id, (str, int)):
        return []
    needle = str(name_or_id).strip()[:100].lower()
    if not needle:
        return []
    matching = [i for i in get_inventory(user_context, max_results=100)
                if needle in str(i.get('product_name', '')).lower() or needle in str(i.get('product_id', '')).lower()]
    return matching[:max_results]


def get_inventory_by_warehouse(name_or_id, user_context=None, max_results=50):
    if not name_or_id or not isinstance(name_or_id, (str, int)):
        return []
    needle = str(name_or_id).strip()[:100].lower()
    if not needle:
        return []
    matching = [i for i in get_inventory(user_context, max_results=100)
                if needle in str(i.get('warehouse_name', '')).lower() or needle in str(i.get('warehouse_id', '')).lower()]
    return matching[:max_results]


def get_active_orders(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    orders = [o for o in _get_live_shared_data(user_context).get('orders', [])
              if str(o.get('status', '')).lower() not in {'delivered', 'rejected'}]
    return orders[:max_results]


def get_order_details(order_id, user_context=None):
    if not order_id or not isinstance(order_id, (str, int)):
        return None
    needle = str(order_id).strip()[:50]
    if not needle:
        return None
    data = _get_live_shared_data(user_context)
    return next((o for o in data.get('orders', [])
                 if str(o.get('id', '')).upper() == needle.upper() or str(o.get('order_number', '')).upper() == needle.upper()), None)


def get_customers(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    cust = _get_live_shared_data(user_context).get('customers', [])
    return cust[:max_results]


def get_products(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    prods = _get_live_shared_data(user_context).get('products', [])
    return prods[:max_results]


def get_shipments(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    ships = _get_live_shared_data(user_context).get('shipments', [])
    return ships[:max_results]


def get_payments(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    pays = _get_live_shared_data(user_context).get('payments', [])
    return pays[:max_results]


def get_accounts(user_context=None, max_results=50):
    if user_context and user_context.get('authenticated') is False:
        return []
    accs = _get_live_shared_data(user_context).get('accounts', [])
    return accs[:max_results]


def get_application_info(user_context=None):
    return {
        'company': 'AquaFoods',
        'model': 'Raw and processed shrimp sourcing from India to U.S. fulfillment, supply chain distribution',
        'available_modules': list(DOMAINS),
    }
