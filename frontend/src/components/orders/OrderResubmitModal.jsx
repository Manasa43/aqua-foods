/* eslint-disable react/prop-types */
import { useState } from 'react'
import Modal from '../common/Modal'
import { resubmitOrderApi } from '../../services/api'

export default function OrderResubmitModal({ order, warehouses = [], onClose, onResubmitted }) {
  const [warehouseId, setWarehouseId] = useState(order.warehouse_id || (warehouses[0]?.id || ''))
  const [quantity, setQuantity] = useState(order.quantity || '')
  const [price, setPrice] = useState(order.price || '')
  const [specification, setSpecification] = useState(order.specification || '')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const numQty = parseFloat(quantity) || 0
  const numPrice = parseFloat(price) || 0
  const calculatedTotal = (numQty * numPrice).toFixed(2)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    if (numQty <= 0 || numPrice <= 0) {
      setError('Quantity and price must be greater than zero')
      return
    }

    setSubmitting(true)
    try {
      await resubmitOrderApi(order.id, {
        warehouse_id: warehouseId,
        quantity: numQty,
        price: numPrice,
        specification: specification.trim(),
      })
      if (onResubmitted) {
        onResubmitted()
      }
      onClose()
    } catch (err) {
      setError(err.message || 'Failed to resubmit order')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal title={`Correct & Resubmit Order ${order.id}`} onClose={onClose}>
      <form onSubmit={handleSubmit}>
        <div style={{ background: '#fef2f2', border: '1px solid #fecaca', borderRadius: '8px', padding: '12px 16px', marginBottom: '18px' }}>
          <strong style={{ color: '#991b1b', display: 'block', fontSize: '0.85rem', marginBottom: '4px' }}>
            ⚠️ Rejection Reason from Administration:
          </strong>
          <span style={{ color: '#7f1d1d', fontSize: '0.88rem' }}>
            {order.rejection_reason || 'Administrative review rejection'}
          </span>
        </div>

        <div className="form-grid">
          <div>
            <label>Customer</label>
            <input type="text" value={order.customer} disabled style={{ background: '#f1f5f9', cursor: 'not-allowed' }} />
          </div>

          <div>
            <label>Product</label>
            <input type="text" value={`${order.product} (${order.unit})`} disabled style={{ background: '#f1f5f9', cursor: 'not-allowed' }} />
          </div>

          <label>
            Warehouse for packing
            <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} required>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Quantity ({order.unit})
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              required
            />
          </label>

          <label>
            Price (USD / {order.unit})
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              required
            />
          </label>

          <div>
            <label>Calculated Order Total</label>
            <input
              type="text"
              value={`USD ${calculatedTotal}`}
              disabled
              style={{ background: '#f1f5f9', fontWeight: 700, color: '#0f172a' }}
            />
          </div>

          <label className="full-width">
            Specification
            <input
              type="text"
              value={specification}
              onChange={(e) => setSpecification(e.target.value)}
              placeholder="e.g. IQF, peeled and deveined, 1 kg packs"
            />
          </label>
        </div>

        {error && <p className="form-error" style={{ marginTop: '12px' }}>{error}</p>}

        <div className="modal-actions" style={{ marginTop: '18px' }}>
          <button type="button" className="secondary-action" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" className="primary-action" disabled={submitting}>
            {submitting ? 'Resubmitting...' : 'Resubmit for Admin Approval'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

