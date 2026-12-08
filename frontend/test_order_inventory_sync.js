/**
 * Frontend unit tests for Order Approval Inventory Synchronization & Movement History Helpers.
 * Run with: node --test frontend/test_order_inventory_sync.js
 */

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'
import {
  buildApiUrl,
  deliverShipmentApi,
  dispatchShipmentApi,
  fetchInventoryMovementsApi,
  fetchOrderDetailsApi,
  reviewOrderApi,
} from './src/services/api.js'
import {
  formatMovementType,
  formatOrderStatusLabel,
  getAvailableStock,
  isLowStock,
  isReservationMovement,
} from './src/utils/helpers.js'

describe('Frontend Stock & Order Status Helpers', () => {
  it('computes available stock across creation, approval reservation, partial delivery, and full delivery (500 -> 400)', () => {
    const stockBefore = { id: 'INV-1', product_id: 'PRD-001', quantity: 500, reserved: 0 }
    assert.equal(getAvailableStock(stockBefore), 500)

    // After Admin approves 100 kg: On Hand stays 500, Reserved becomes 100, Available becomes 400
    const stockAfterApproval = { ...stockBefore, quantity: 500, reserved: 100 }
    assert.equal(getAvailableStock(stockAfterApproval), 400)

    // After Warehouse dispatches partial 60 kg: On Hand becomes 440, Reserved becomes 40, Available stays 400
    const stockAfterPartialDelivery = { ...stockBefore, quantity: 440, reserved: 40, reorder_level: 100 }
    assert.equal(getAvailableStock(stockAfterPartialDelivery), 400)
    assert.equal(isLowStock(stockAfterPartialDelivery), false)

    // After Warehouse dispatches remaining 40 kg: On Hand becomes 400, Reserved becomes 0, Available stays 400
    const stockAfterFullDelivery = { ...stockBefore, quantity: 400, reserved: 0, reorder_level: 450 }
    assert.equal(getAvailableStock(stockAfterFullDelivery), 400)
    assert.equal(isLowStock(stockAfterFullDelivery), true)
  })

  it('formats Pending orders as Pending Approval and distinguishes reservation vs deduction movements', () => {
    assert.equal(formatOrderStatusLabel('Pending'), 'Pending Approval')
    assert.equal(formatOrderStatusLabel('Pending review'), 'Pending Approval')
    assert.equal(formatOrderStatusLabel('Approved'), 'Approved')

    assert.equal(formatMovementType('ORDER_APPROVAL_RESERVATION'), 'Order Approval Reservation')
    assert.equal(formatMovementType('ORDER_CANCELLATION_RELEASE'), 'Order Cancellation Release')
    assert.equal(formatMovementType('ORDER_APPROVAL_RECONCILE_RESTORE'), 'Approval Stock Reconciliation')
    assert.equal(formatMovementType('SHIPMENT_DISPATCH_DEDUCTION'), 'Shipment Dispatch Deduction')
    assert.equal(
      formatMovementType('SHIPMENT_PARTIAL_DISPATCH_DEDUCTION'),
      'Partial Dispatch Deduction'
    )
    assert.equal(formatMovementType('SHIPMENT_DELIVERY_DEDUCTION'), 'Shipment Delivery Deduction')
    assert.equal(
      formatMovementType('SHIPMENT_PARTIAL_DELIVERY_DEDUCTION'),
      'Partial Delivery Deduction'
    )

    assert.equal(isReservationMovement('ORDER_APPROVAL_RESERVATION'), true)
    assert.equal(isReservationMovement('ORDER_CANCELLATION_RELEASE'), true)
    assert.equal(isReservationMovement('SHIPMENT_DISPATCH_DEDUCTION'), false)
    assert.equal(isReservationMovement('SHIPMENT_DELIVERY_DEDUCTION'), false)
  })

  it('keeps only the single Inventory table without Stock Transaction/Transfer History', () => {
    const source = readFileSync(
      new URL('./src/components/inventory/InventoryTable.jsx', import.meta.url),
      'utf8'
    )
    assert.equal((source.match(/<table\b/g) || []).length, 1)
    assert.equal(source.includes('Stock Transaction History'), false)
    assert.equal(source.includes('Stock Transfer History'), false)
    assert.equal(source.includes('fetchInventoryMovementsApi'), false)
    for (const col of ['Product', 'Warehouse', 'On hand', 'Reserved', 'Available', 'Reorder level', 'Status']) {
      assert.equal(source.includes(`<th>${col}</th>`), true, `Missing column ${col}`)
    }
  })
})

describe('Frontend Order Review, Shipment Delivery & Stock Movement API Helpers', () => {
  it('calls review, details, filtered movements, and shipment delivery endpoints cleanly', async () => {
    const calls = []
    const originalFetch = globalThis.fetch
    const storage = new Map()
    globalThis.localStorage = {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    }
    globalThis.localStorage.setItem('abc_auth_token', 'admin-jwt')

    globalThis.fetch = async (url, init = {}) => {
      calls.push({ url, method: init.method || 'GET', body: init.body })
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({ movements: [], status: 'Approved' }),
      }
    }

    try {
      await reviewOrderApi('ORD-123', 'approve')
      await fetchOrderDetailsApi('ORD-123')
      await fetchInventoryMovementsApi({ orderId: 'ORD-123', productId: 'PRD-001' })
      await dispatchShipmentApi('SHP-123', { dispatched_quantity: 60, partial: true })
      await deliverShipmentApi('SHP-123', { delivered_quantity: 40 })

      assert.equal(calls.length, 5)
      assert.equal(calls[0].url, buildApiUrl('/api/orders/ORD-123/review'))
      assert.equal(calls[0].method, 'PATCH')
      assert.equal(JSON.parse(calls[0].body).decision, 'approve')
      assert.equal(calls[1].url, buildApiUrl('/api/orders/ORD-123/details'))
      assert.equal(
        calls[2].url,
        buildApiUrl('/api/inventory/movements?order_id=ORD-123&product_id=PRD-001')
      )
      assert.equal(calls[3].url, buildApiUrl('/api/shipments/SHP-123/dispatch'))
      assert.equal(calls[3].method, 'POST')
      assert.equal(JSON.parse(calls[3].body).dispatched_quantity, 60)
      assert.equal(calls[4].url, buildApiUrl('/api/shipments/SHP-123/deliver'))
      assert.equal(calls[4].method, 'POST')
      assert.equal(JSON.parse(calls[4].body).delivered_quantity, 40)
    } finally {
      globalThis.fetch = originalFetch
      delete globalThis.localStorage
    }
  })
})
