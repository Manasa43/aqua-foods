/* eslint-disable react/prop-types */
import { useState } from 'react'
import { apiRequest } from '../../services/api'
import Modal from '../common/Modal'

export default function PriceModal({ product, history, onClose, onSave }) {
  const [price, setPrice] = useState(product.price)
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')

  const submit = (event) => {
    event.preventDefault()
    apiRequest(`/api/products/${product.id}/price`, {
      method: 'PUT',
      body: JSON.stringify({ price, reason }),
    })
      .then(onSave)
      .catch((saveError) => setError(saveError.message))
  }


  return (
    <Modal title={product.name} onClose={onClose}>
      <p className="modal-description">{product.specification}</p>
      <form onSubmit={submit}>
        <div className="form-grid">
          <label className="full-width">
            New price (USD / {product.unit})
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={price}
              onChange={(event) => setPrice(event.target.value)}
              required
            />
          </label>

          <label className="full-width">
            Why is the price changing?
            <input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Example: Seasonal supply pressure"
            />
          </label>
        </div>

        {error && <p className="form-error">{error}</p>}

        <div className="modal-actions">
          <button type="button" className="secondary-action" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="primary-action">
            Save price
          </button>
        </div>
      </form>

      <div className="history">
        <div className="history-heading">
          <h3>Price history</h3>
          <span>{history.length} observations</span>
        </div>
        {history.map((entry) => (
          <div className="history-row" key={`${entry.date}-${entry.price}`}>
            <strong>USD {entry.price.toFixed(2)}</strong>
            <span>{entry.date}</span>
            <p>{entry.reason}</p>
          </div>
        ))}
      </div>
    </Modal>
  )
}
