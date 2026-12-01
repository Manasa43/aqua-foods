def find_stock(inventory, warehouse_id, product_id):
    return next(
        (item for item in inventory if item['warehouse_id'] == warehouse_id and item['product_id'] == product_id),
        None,
    )


def available_quantity(stock):
    if not stock:
        return 0.0
    qty = round(float(stock.get('quantity') or 0), 2)
    reserved = max(0.0, round(float(stock.get('reserved') or 0), 2))
    return max(0.0, round(qty - reserved, 2))


def reserve(stock, quantity):
    curr = max(0.0, round(float(stock.get('reserved') or 0), 2))
    stock['reserved'] = round(curr + float(quantity), 2)


def release(stock, quantity):
    curr = max(0.0, round(float(stock.get('reserved') or 0), 2))
    stock['reserved'] = max(0.0, round(curr - float(quantity), 2))