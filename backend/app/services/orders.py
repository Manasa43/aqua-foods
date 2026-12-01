from datetime import datetime, timezone
from uuid import uuid4


def build_order(customer, product, warehouse, quantity, price, specification='', created_by=None, creator_name=None):
    now_iso = datetime.now(timezone.utc).date().isoformat()
    return {
        'id': f'ORD-{uuid4().hex[:12].upper()}',
        'customer_id': customer['id'],
        'customer': customer['name'],
        'product_id': product['id'],
        'product': product['name'],
        'specification': specification or product.get('specification', ''),
        'quantity': quantity,
        'unit': product['unit'],
        'price': price,
        'total': round(quantity * price, 2),
        'warehouse_id': warehouse['id'],
        'warehouse': warehouse['name'],
        'status': 'Pending review',
        'date': now_iso,
        'created_by': created_by,
        'rejection_reason': None,
        'status_history': [
            {
                'status': 'Pending review',
                'date': now_iso,
                'by': creator_name or 'Salesperson',
                'note': 'Order submitted for review',
            }
        ],
    }
