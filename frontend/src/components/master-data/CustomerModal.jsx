/* eslint-disable react/prop-types */
import { useState } from 'react'
import { createCustomerApi } from '../../services/api'
import Modal from '../common/Modal'

export default function CustomerModal({ onClose, onSave }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [contact, setContact] = useState('')
  const [phone, setPhone] = useState('')
  const [address, setAddress] = useState('')
  const [creditLimit, setCreditLimit] = useState('50000')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    const trimmedName = name.trim()
    const trimmedEmail = email.trim().toLowerCase()
    const trimmedContact = contact.trim()
    const trimmedPhone = phone.trim()
    const trimmedAddress = address.trim()

    if (!trimmedName) {
      setError('Customer / Company name is required.')
      return
    }

    if (!trimmedEmail) {
      setError('Customer email address is required.')
      return
    }

    if (!/\S+@\S+\.\S+/.test(trimmedEmail)) {
      setError('Please enter a valid email address (e.g. name@company.com).')
      return
    }

    const parsedCredit = parseFloat(creditLimit)
    if (isNaN(parsedCredit) || parsedCredit < 0) {
      setError('Credit limit must be a valid non-negative number.')
      return
    }

    setSubmitting(true)
    try {
      const payload = {
        name: trimmedName,
        email: trimmedEmail,
        contact: trimmedContact || undefined,
        phone: trimmedPhone || undefined,
        address: trimmedAddress || undefined,
        credit_limit: parsedCredit,
      }

      const res = await createCustomerApi(payload)
      if (onSave) {
        await onSave(res)
      }
    } catch (err) {
      setError(err?.message || 'Failed to create customer. Please check the information and try again.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal title="Add New Customer" onClose={onClose}>
      <p className="modal-description" style={{ marginBottom: '16px' }}>
        Create a new customer profile. An email address is required for invoicing, communications, and QuickBooks synchronization.
      </p>

      <form onSubmit={handleSubmit}>
        <div className="form-grid">
          {error && <div className="full-width form-error">{error}</div>}

          <div className="full-width">
            <label htmlFor="customer_name" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Customer / Company Name <span style={{ color: '#dc2626' }}>*</span>
            </label>
            <input
              id="customer_name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Pacific Coast Seafoods"
              required
              autoFocus
              disabled={submitting}
            />
          </div>

          <div className="full-width">
            <label htmlFor="customer_email" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Email Address <span style={{ color: '#dc2626' }}>*</span>
            </label>
            <input
              id="customer_email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="e.g. orders@pacificcoast.com"
              required
              disabled={submitting}
            />
            <span style={{ fontSize: '0.75rem', color: '#6b7280', display: 'block', marginTop: '4px' }}>
              Used for invoices, account statements, and QuickBooks Sandbox linking.
            </span>
          </div>

          <div>
            <label htmlFor="customer_contact" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Primary Contact Person
            </label>
            <input
              id="customer_contact"
              type="text"
              value={contact}
              onChange={(e) => setContact(e.target.value)}
              placeholder="e.g. Sarah Jenkins"
              disabled={submitting}
            />
          </div>

          <div>
            <label htmlFor="customer_phone" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Phone Number
            </label>
            <input
              id="customer_phone"
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="e.g. +1 (555) 345-6789"
              disabled={submitting}
            />
          </div>

          <div className="full-width">
            <label htmlFor="customer_address" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Billing & Delivery Address
            </label>
            <textarea
              id="customer_address"
              rows={2}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="e.g. 100 Marina Boulevard, Suite 300, Seattle, WA 98101"
              disabled={submitting}
              style={{
                width: '100%',
                padding: '8px 12px',
                borderRadius: '8px',
                border: '1px solid #d1d5db',
                fontSize: '0.9rem',
                fontFamily: 'inherit',
                resize: 'vertical',
              }}
            />
          </div>

          <div className="full-width">
            <label htmlFor="customer_credit" style={{ display: 'block', fontWeight: 600, marginBottom: '6px' }}>
              Initial Credit Limit (USD)
            </label>
            <input
              id="customer_credit"
              type="number"
              min="0"
              step="500"
              value={creditLimit}
              onChange={(e) => setCreditLimit(e.target.value)}
              placeholder="50000"
              disabled={submitting}
            />
            <span style={{ fontSize: '0.75rem', color: '#6b7280', display: 'block', marginTop: '4px' }}>
              Default: $50,000.00. Controls maximum accounts balance before credit hold.
            </span>
          </div>
        </div>

        <div className="modal-actions" style={{ marginTop: '16px' }}>
          <button
            type="button"
            className="secondary-action"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </button>
          <button
            type="submit"
            className="primary-action"
            disabled={submitting}
          >
            {submitting ? 'Adding Customer...' : 'Add Customer'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
