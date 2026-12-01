# AquaFoods application operations

Source: backend/app/services/orders.py and backend/app/services/inventory.py.
These describe the implemented application, not a claim about company-wide policy.

An order records a customer, product, warehouse, quantity, unit price and specification.
New orders start in Pending review status. Their total is quantity multiplied by
unit price, rounded to two decimal places. The specification supplied for an order
is used when present; otherwise the product specification is used. Order dates use UTC.

Inventory records connect a product to a warehouse. On-hand stock is the quantity
field. Available stock is on-hand quantity minus reserved quantity. Reserving stock
increases the reserved quantity; releasing stock decreases the reserved quantity.
Current quantities, product specifications and prices must always come from the
current database context, rather than this document or previous chat messages.
