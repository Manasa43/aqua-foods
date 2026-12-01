export const SHIPMENT_STAGES = [
  'Ordered',
  'Packed',
  'In Transit',
  'Out for Delivery',
  'Delivered',
]

const STAGE_BY_LOWER = {
  ordered: 'Ordered',
  packed: 'Packed',
  'in transit': 'In Transit',
  'out for delivery': 'Out for Delivery',
  delivered: 'Delivered',
}

export function normalizeShipmentStage(status) {
  if (!status || typeof status !== 'string') return 'Ordered'
  const key = status.trim().toLowerCase()
  return STAGE_BY_LOWER[key] || status.trim()
}

export function getNextShipmentStage(status) {
  const canonical = normalizeShipmentStage(status)
  const index = SHIPMENT_STAGES.indexOf(canonical)
  if (index === -1 || index >= SHIPMENT_STAGES.length - 1) {
    return null
  }
  return SHIPMENT_STAGES[index + 1]
}

export function isShipmentDelivered(status) {
  return normalizeShipmentStage(status) === 'Delivered'
}

