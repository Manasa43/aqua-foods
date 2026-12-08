/**
 * Operations utility helpers for stock and entity lookups.
 */

/**
 * Cleanly format numbers and quantities with thousands separators and rounded decimals.
 * Prevents IEEE-754 binary floating-point artifacts like 1852.8700000000001.
 */
export function formatQuantity(value, decimals = 2) {
  if (value === null || value === undefined || isNaN(value)) return '0'
  const num = Number(value)
  const rounded = Number(num.toFixed(decimals))
  return rounded.toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  })
}

/**
 * Calculates available stock (on-hand quantity minus reserved stock).
 * Enforces that reserved stock is non-negative and available stock is never negative.
 */
export function getAvailableStock(item) {
  if (!item) return 0
  const qty = Number(item.quantity) || 0
  const reserved = Math.max(0, Number(item.reserved) || 0)
  return Math.max(0, Number((qty - reserved).toFixed(2)))
}

export function isLowStock(item) {
  if (!item) return false
  const available = getAvailableStock(item)
  const reorder = Number(item.reorder_level) || 0
  return available <= reorder
}

export function findProduct(products, id) {
  return products?.find((item) => item.id === id) || { name: id }
}

export function findWarehouse(warehouses, id) {
  return warehouses?.find((item) => item.id === id) || { name: id }
}

export function formatOrderStatusLabel(status) {
  if (status === 'Pending' || status === 'Pending review') {
    return 'Pending Approval'
  }
  return status || ''
}

export function isReservationMovement(movementType) {
  const normalized = String(movementType || '').toUpperCase().trim()
  return (
    normalized === 'ORDER_APPROVAL_RESERVATION' ||
    normalized === 'ORDER_CANCELLATION_RELEASE' ||
    normalized === 'SHIPMENT_SHORT_CLOSE_RELEASE'
  )
}

export function formatMovementType(movementType) {
  const normalized = String(movementType || '').toUpperCase().trim()
  if (normalized === 'ORDER_APPROVAL_RESERVATION') {
    return 'Order Approval Reservation'
  }
  if (normalized === 'ORDER_CANCELLATION_RELEASE') {
    return 'Order Cancellation Release'
  }
  if (normalized === 'ORDER_APPROVAL_RECONCILE_RESTORE') {
    return 'Approval Stock Reconciliation'
  }
  if (normalized === 'SHIPMENT_DISPATCH_DEDUCTION') {
    return 'Shipment Dispatch Deduction'
  }
  if (normalized === 'SHIPMENT_PARTIAL_DISPATCH_DEDUCTION') {
    return 'Partial Dispatch Deduction'
  }
  if (normalized === 'SHIPMENT_DELIVERY_DEDUCTION') {
    return 'Shipment Delivery Deduction'
  }
  if (normalized === 'SHIPMENT_PARTIAL_DELIVERY_DEDUCTION') {
    return 'Partial Delivery Deduction'
  }
  if (normalized === 'SHIPMENT_SHORT_CLOSE_RELEASE') {
    return 'Short-Close Reservation Release'
  }
  if (normalized === 'ORDER_APPROVAL_DEDUCTION') {
    return 'Order Approval Deduction'
  }
  if (normalized === 'ORDER_CANCELLATION_RESTORE') {
    return 'Order Cancellation Restore'
  }
  return movementType ? String(movementType).replaceAll('_', ' ') : 'Stock Movement'
}

