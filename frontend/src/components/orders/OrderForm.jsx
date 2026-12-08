/* eslint-disable react/prop-types */
import { useState } from 'react'
import { apiRequest } from '../../services/api'
import Modal from '../common/Modal'

export default function OrderForm({ customers, products, warehouses, inventory = [], onClose, onCreated }) {
  const [form, setForm] = useState({
    customer_id: customers[0]?.id || '',
    product_id: products[0]?.id || '',
    warehouse_id: warehouses[0]?.id || '',
    specification: '',
    quantity: '',
    price: products[0]?.price || '',
  })
  const [error, setError] = useState('')

  const selected = products.find((item) => item.id === form.product_id)
  const matchingStock = inventory.find(
    (item) => item.warehouse_id === form.warehouse_id && item.product_id === form.product_id
  )
  const availableStock = matchingStock
    ? Math.max(0, Number(matchingStock.quantity || 0) - Math.max(0, Number(matchingStock.reserved || 0)))
    : 0
  const requestedQty = Number(form.quantity || 0)
  const hasLowOrInsufficientStock = requestedQty > 0 && requestedQty > availableStock

  const change = (event) => setForm({ ...form, [event.target.name]: event.target.value })

  const submit = (event) => {
    event.preventDefault()
    apiRequest('/api/orders', {
      method: 'POST',
      body: JSON.stringify({
        ...form,
        specification: form.specification || selected?.specification || '',
      }),
    })
      .then(onCreated)
      .catch((saveError) => setError(saveError.message))
  }


  return (
    <Modal title="Place new order" onClose={onClose}>
      <form onSubmit={submit}>
        <div className="form-grid">
          <label>
            Customer
            <select name="customer_id" value={form.customer_id} onChange={change}>
              {customers.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Fulfillment Warehouse
            <select name="warehouse_id" value={form.warehouse_id} onChange={change}>
              {warehouses.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Product
            <select
              name="product_id"
              value={form.product_id}
              onChange={(event) => {
                const value = event.target.value
                setForm({
                  ...form,
                  product_id: value,
                  price: products.find((item) => item.id === value)?.price || '',
                })
              }}
            >
              {products.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Quantity ({selected?.unit})
            <input
              name="quantity"
              type="number"
              min="0.01"
              step="0.01"
              value={form.quantity}
              onChange={change}
              required
            />
          </label>

          <label>
            Price (USD / {selected?.unit})
            <input
              name="price"
              type="number"
              min="0.01"
              step="0.01"
              value={form.price}
              onChange={change}
              required
            />
          </label>

          <label className="full-width">
            Specification
            <input
              name="specification"
              value={form.specification || selected?.specification || ''}
              onChange={change}
            />
          </label>
        </div>

        <div
          style={{
            marginTop: '12px',
            padding: '10px 12px',
            borderRadius: '8px',
            fontSize: '0.82rem',
            background: hasLowOrInsufficientStock ? '#fffbeb' : '#f0fdfa',
            border: `1px solid ${hasLowOrInsufficientStock ? '#fde68a' : '#99f6e4'}`,
            color: hasLowOrInsufficientStock ? '#92400e' : '#115e59',
          }}
        >
          <strong>Informational Stock Check:</strong>{' '}
          {matchingStock
            ? `${availableStock.toFixed(2)} ${selected?.unit || 'kg'} available at selected warehouse.`
            : 'No inventory record at selected warehouse.'}{' '}
          {hasLowOrInsufficientStock
            ? 'Requested quantity exceeds current available stock; order can still be submitted as Pending, but Admin approval requires sufficient available stock.'
            : 'Stock is not deducted upon submission; required quantity will be reserved on Admin approval and deducted upon delivery.'}
        </div>

        {error && <p className="form-error">{error}</p>}

        <div className="modal-actions">
          <button type="button" className="secondary-action" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="primary-action">
            Submit for review
          </button>
        </div>
      </form>
    </Modal>
  )
}

