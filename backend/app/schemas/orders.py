class OrderValidationError(ValueError):
    pass


def parse_order_values(payload, default_price):
    try:
        quantity = round(float(payload['quantity']), 2)
        price = round(float(payload.get('price', default_price)), 2)
    except (KeyError, TypeError, ValueError) as error:
        raise OrderValidationError('Quantity and price must be valid numbers') from error
    if quantity <= 0 or price <= 0:
        raise OrderValidationError('Quantity and price must be greater than zero')
    return quantity, price