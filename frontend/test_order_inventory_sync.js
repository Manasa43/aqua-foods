/**
 * Frontend unit tests for Order Approval Inventory Synchronization & Movement History Helpers.
 * Run with: node --test frontend/test_order_inventory_sync.js
 */

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildApiUrl,
  fetchInventoryMovementsApi,
  fetchOrderDetailsApi,
  reviewOrderApi,
} from './src/services/api.js'
import {
  formatMovementType,
  formatOrderStatusLabel,
  getAvailableStock,
} from './src/utils/helpers.js'

describe('Frontend Stock & Order Status Helpers', () => {
  it('computes available stock accurately before and after approval deduction (500 -> 400)', () => {
    const stockBefore = { id: 'INV-1', product_id: 'PRD-001', quantity: 500, reserved: 0 }
    assert.equal(getAvailableStock(stockBefore), 500)

    const stockAfterApproval = { ...stockBefore, quantity: 400 }
    assert.equal(getAvailableStock(stockAfterApproval), 400)

    const stockWithReserved = { id: 'INV-2', product_id: 'PRD-002', quantity: 500, reserved: 150 }
    assert.equal(getAvailableStock(stockWithReserved), 350)
  })

  it('formats Pending orders as Pending Approval and formats movement types cleanly', () => {
    assert.equal(formatOrderStatusLabel('Pending'), 'Pending Approval')
    assert.equal(formatOrderStatusLabel('Pending review'), 'Pending Approval')
    assert.equal(formatOrderStatusLabel('Approved'), 'Approved')

    assert.equal(formatMovementType('ORDER_APPROVAL_DEDUCTION'), 'Order Approval Deduction')
    assert.equal(formatMovementType('ORDER_CANCELLATION_RESTORE'), 'Order Cancellation Restore')
  })
})

describe('Frontend Order Review & Stock Movement API Helpers', () => {
  it('calls review, details, and filtered inventory movements endpoints cleanly', async () => {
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

      assert.equal(calls.length, 3)
      assert.equal(calls[0].url, buildApiUrl('/api/orders/ORD-123/review'))
      assert.equal(calls[0].method, 'PATCH')
      assert.equal(JSON.parse(calls[0].body).decision, 'approve')
      assert.equal(calls[1].url, buildApiUrl('/api/orders/ORD-123/details'))
      assert.equal(
        calls[2].url,
        buildApiUrl('/api/inventory/movements?order_id=ORD-123&product_id=PRD-001')
      )
    } finally {
      globalThis.fetch = originalFetch
      delete globalThis.localStorage
    }
  })
})
