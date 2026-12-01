"""
Authoritative minimal section preview and navigation generator for AquaFoods AI Chatbot.

When users request an application section (e.g. "Show inventory", "Show orders",
"Show shipments", "Show payments"), generates a minimal visual payload containing ONLY:
1. Section name
2. Instruction: "Click image to view full preview"
3. One genuine screenshot preview target
4. Navigation button: "Click to go to [Section Name]"

Strictly excludes KPI cards, charts, data tables, metrics, and unnecessary text.
Preserves existing role-based access control and navigation permissions.
"""

from typing import Any, Dict, Optional, Set

SECTIONS_CONFIG = [
    {
        'id': 'orders',
        'name': 'Order Operations',
        'path': '/orders',
        'roles': {'ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'},
        'keywords': ['order', 'orders'],
    },
    {
        'id': 'inventory',
        'name': 'Inventory',
        'path': '/inventory',
        'roles': {'ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'},
        'keywords': ['inventory', 'stock'],
    },
    {
        'id': 'shipments',
        'name': 'Shipments',
        'path': '/shipments',
        'roles': {'ADMIN', 'WAREHOUSE_PERSON'},
        'keywords': ['shipment', 'shipments', 'shipping', 'carrier', 'tracking'],
    },
    {
        'id': 'payments',
        'name': 'Payments',
        'path': '/accounts',
        'filter': 'payments',
        'roles': {'ADMIN', 'SALES_PERSON'},
        'keywords': ['payment', 'payments'],
    },
    {
        'id': 'accounts',
        'name': 'Accounts & Credit',
        'path': '/accounts',
        'filter': 'accounts',
        'roles': {'ADMIN', 'SALES_PERSON'},
        'keywords': ['account', 'accounts', 'credit', 'balance', 'balances'],
    },
    {
        'id': 'warehouses',
        'name': 'Warehouses',
        'path': '/warehouses',
        'roles': {'ADMIN', 'WAREHOUSE_PERSON'},
        'keywords': ['warehouse', 'warehouses', 'facility', 'facilities', 'cold store'],
    },
    {
        'id': 'invoices',
        'name': 'Invoices & QBO Sync',
        'path': '/invoices',
        'roles': {'ADMIN', 'SALES_PERSON'},
        'keywords': ['invoice', 'invoices', 'qbo'],
    },
    {
        'id': 'customers',
        'name': 'Customer Master',
        'path': '/customers',
        'roles': {'ADMIN', 'SALES_PERSON'},
        'keywords': ['customer', 'customers', 'buyer', 'buyers'],
    },
    {
        'id': 'products',
        'name': 'Product Master',
        'path': '/products',
        'roles': {'ADMIN', 'SALES_PERSON'},
        'keywords': ['product', 'products', 'species', 'catalog'],
    },
    {
        'id': 'dashboard',
        'name': 'Dashboard',
        'path': '/dashboard',
        'roles': {'ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'},
        'keywords': ['dashboard', 'sales summary', 'sales overview', 'summary', 'overview', 'revenue'],
    },
]


def _check_module_allowed(roles_allowed: Set[str], role: Optional[str]) -> bool:
    """Check if the user's role is permitted to access the module."""
    if not role or role == 'ADMIN':
        return True
    return role in roles_allowed


def match_section(message: Optional[str] = None, intent: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Match user query to the appropriate application section."""
    msg_lower = (message or '').strip().lower()

    # Direct keyword matching prioritized
    # Check specific compound phrases first
    if any(k in msg_lower for k in ['payment', 'payments']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'payments'), None)

    if any(k in msg_lower for k in ['account', 'accounts', 'credit']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'accounts'), None)

    if any(k in msg_lower for k in ['shipment', 'shipments', 'shipping', 'tracking']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'shipments'), None)

    if any(k in msg_lower for k in ['inventory', 'stock']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'inventory'), None)

    if any(k in msg_lower for k in ['warehouse', 'warehouses', 'cold store', 'facility', 'facilities']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'warehouses'), None)

    if any(k in msg_lower for k in ['invoice', 'invoices']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'invoices'), None)

    if any(k in msg_lower for k in ['customer', 'customers']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'customers'), None)

    if any(k in msg_lower for k in ['product', 'products', 'species']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'products'), None)

    if any(k in msg_lower for k in ['dashboard', 'sales summary', 'sales overview', 'revenue']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'dashboard'), None)

    if any(k in msg_lower for k in ['order', 'orders']):
        return next((s for s in SECTIONS_CONFIG if s['id'] == 'orders'), None)

    # Secondary intent matching
    intent_map = {
        'order_status': 'orders',
        'inventory_query': 'inventory',
        'shipment_tracking': 'shipments',
        'payment_status': 'payments',
        'warehouse_information': 'warehouses',
        'sales_summary': 'dashboard',
    }

    if intent in intent_map:
        target_id = intent_map[intent]
        return next((s for s in SECTIONS_CONFIG if s['id'] == target_id), None)

    return None


def generate_visual_response(
    message: Optional[str] = None,
    intent: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    user_context: Optional[Dict[str, Any]] = None
) -> Optional[Dict[str, Any]]:
    """
    Generate minimal section preview and navigation response.
    Returns ONLY:
      - section_name
      - instruction: "Click image to view full preview"
      - button_label: "Click to go to [Section Name]"
      - screenshot_target
      - path
    Strictly excludes KPI cards, charts, tables, and extra data summaries.
    """
    section = match_section(message, intent=intent)
    if not section:
        return None

    role = (user_context or {}).get('role')
    if not _check_module_allowed(section['roles'], role):
        # Role not authorized for this section
        return None

    section_id = section['id']
    section_name = section['name']
    path = section['path']
    filter_param = section.get('filter')

    msg_lower = (message or '').lower()
    if section_id == 'orders':
        if 'today' in msg_lower:
            filter_param = 'today'
        elif any(k in msg_lower for k in ['pending', 'review']):
            filter_param = 'pending'
        elif 'approved' in msg_lower:
            filter_param = 'approved'

    return {
        'type': 'section_preview',
        'section_id': section_id,
        'section_name': section_name,
        'instruction': 'Click image to view full preview',
        'button_label': f'Click to go to {section_name}',
        'path': path,
        'filter': filter_param,
        'screenshot_target': section_id,
    }
