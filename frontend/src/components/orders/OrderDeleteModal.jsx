/* eslint-disable react/prop-types */
import { useState } from 'react'
import Modal from '../common/Modal'
import Status from '../common/Status'
import { formatQuantity } from '../../utils/helpers'

export default function OrderDeleteModal({
  order,
  invoices = [],
  shipments = [],
  onClose,
  onConfirm,
}) {
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  if (!order) return null

  const linkedInvoice = invoices.find(
    (inv) => inv.order_id === order.id || (order.invoice_id && inv.id === order.invoice_id)
  )

  const linkedShipments = shipments.filter((shp) => shp.order_id === order.id)

  const hasPayments = Boolean(
    linkedInvoice &&
      (Number(linkedInvoice.paid_amount || 0) > 0 ||
        linkedInvoice.status === 'PAID' ||
        linkedInvoice.status === 'PARTIALLY_PAID')
  )

  const hasActiveShipment = linkedShipments.some((shp) => {
    const s = String(shp.status || '').toLowerCase()
    return ['delivered', 'in-transit', 'in transit', 'out-for-delivery', 'completed'].includes(s)
  })

  const isApprovedOrLinked = Boolean(
    order.status === 'Approved' ||
      order.invoice_id ||
      linkedInvoice ||
      linkedShipments.length > 0
  )

  const isBlocked = hasPayments || hasActiveShipment
  const isSoftDelete = isApprovedOrLinked && !isBlocked

  const handleConfirm = async () => {
    setError('')
    if (isBlocked) {
      if (hasPayments) {
        setError('Cannot delete or cancel: payments have been recorded for this order.')
      } else {
        setError('Cannot delete or cancel: active shipment is already in transit or delivered.')
      }
      return
    }

    setSubmitting(true)
    try {
      await onConfirm(reason.trim())
    } catch (err) {
      setError(err.message || 'Failed to delete order')
      setSubmitting(false)
    }
  }

  return (
    <Modal title={`Delete Order ${order.id}`} onClose={onClose}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
        {/* Order Identification Card */}
        <div
          style={{
            background: '#f8fafc',
            border: '1px solid #e2e8f0',
            borderRadius: '8px',
            padding: '14px 16px',
            fontSize: '0.86rem',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: '10px',
              paddingBottom: '8px',
              borderBottom: '1px solid #e2e8f0',
            }}
          >
            <div>
              <span style={{ color: 'var(--muted)', fontSize: '0.75rem', display: 'block' }}>
                Order ID
              </span>
              <strong style={{ fontSize: '1rem', color: 'var(--ink)' }}>{order.id}</strong>
            </div>
            <Status value={order.status} />
          </div>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
              gap: '10px',
            }}
          >
            <div>
              <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.74rem' }}>
                Customer
              </span>
              <strong>{order.customer}</strong>
            </div>
            <div>
              <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.74rem' }}>
                Date
              </span>
              <strong>{order.date}</strong>
            </div>
            <div>
              <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.74rem' }}>
                Product &amp; Specification
              </span>
              <strong>{order.product}</strong>
              <div style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
                {order.specification}
              </div>
            </div>
            <div>
              <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.74rem' }}>
                Quantity &amp; Total
              </span>
              <strong>
                {formatQuantity(order.quantity)} {order.unit} &middot; USD{' '}
                {Number(order.total || 0).toFixed(2)}
              </strong>
            </div>
            <div>
              <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.74rem' }}>
                Warehouse
              </span>
              <strong>{order.warehouse}</strong>
            </div>
          </div>
        </div>

        {/* Safety and Workflow Indicators */}
        {hasPayments && (
          <div
            style={{
              background: '#fef2f2',
              border: '1px solid #fecaca',
              borderRadius: '8px',
              padding: '12px 16px',
              fontSize: '0.85rem',
              color: '#991b1b',
            }}
          >
            <strong>⛔ Financial Record Protection:</strong>
            <p style={{ margin: '4px 0 0 0' }}>
              This order has collected payments recorded in QuickBooks / financial accounts. To
              maintain audit compliance and QuickBooks integrity, this order cannot be deleted or
              cancelled. Please unallocate or refund the payments before proceeding.
            </p>
          </div>
        )}

        {!hasPayments && hasActiveShipment && (
          <div
            style={{
              background: '#fef2f2',
              border: '1px solid #fecaca',
              borderRadius: '8px',
              padding: '12px 16px',
              fontSize: '0.85rem',
              color: '#991b1b',
            }}
          >
            <strong>⛔ Fulfillment Protection:</strong>
            <p style={{ margin: '4px 0 0 0' }}>
              This order has a linked shipment currently in transit or delivered. Orders with active
              or completed shipments cannot be removed.
            </p>
          </div>
        )}

        {!isBlocked && isSoftDelete && (
          <div
            style={{
              background: '#eff6ff',
              border: '1px solid #bfdbfe',
              borderRadius: '8px',
              padding: '12px 16px',
              fontSize: '0.85rem',
              color: '#1e40af',
            }}
          >
            <strong>🛡️ Data Safety &amp; Cancellation Workflow:</strong>
            <p style={{ margin: '4px 0 0 0' }}>
              This order was previously approved with invoice and stock movements. In accordance with
              data safety policies, confirming will <strong>safely Cancel</strong> the order:
            </p>
            <ul style={{ margin: '6px 0 0 18px', padding: 0 }}>
              <li>Deducted warehouse stock will be automatically restored.</li>
              <li>Generated invoice will be marked as Voided.</li>
              <li>Pending QuickBooks sync jobs will be safely cancelled.</li>
              <li>Full audit history will be preserved.</li>
            </ul>
          </div>
        )}

        {!isBlocked && !isSoftDelete && (
          <div
            style={{
              background: '#fffbeb',
              border: '1px solid #fef3c7',
              borderRadius: '8px',
              padding: '12px 16px',
              fontSize: '0.85rem',
              color: '#92400e',
            }}
          >
            <strong>⚠️ Permanent Deletion Confirmation:</strong>
            <p style={{ margin: '4px 0 0 0' }}>
              This order is unapproved with no financial transactions or stock deductions. Confirming
              will permanently remove this order from the system.
            </p>
          </div>
        )}

        {/* Reason field */}
        {!isBlocked && (
          <div>
            <label
              htmlFor="deleteReasonInput"
              style={{
                display: 'block',
                fontWeight: 600,
                fontSize: '0.84rem',
                color: '#334155',
                marginBottom: '6px',
              }}
            >
              Reason for deletion / cancellation:
            </label>
            <textarea
              id="deleteReasonInput"
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. Customer cancelled order, incorrect specification entered..."
              style={{
                width: '100%',
                padding: '8px 10px',
                borderRadius: '6px',
                border: '1px solid #cbd5e1',
                fontSize: '0.85rem',
                boxSizing: 'border-box',
              }}
            />
          </div>
        )}

        {error && (
          <div
            className="form-error"
            style={{
              padding: '8px 12px',
              background: '#fff2f0',
              borderRadius: '6px',
              fontSize: '0.85rem',
            }}
          >
            {error}
          </div>
        )}

        {/* Action Buttons */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'flex-end',
            gap: '10px',
            marginTop: '8px',
            borderTop: '1px solid #e2e8f0',
            paddingTop: '14px',
          }}
        >
          <button
            type="button"
            className="secondary-action"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </button>

          {!isBlocked && (
            <button
              type="button"
              className="secondary-action reject"
              style={{
                background: '#dc2626',
                color: '#ffffff',
                borderColor: '#dc2626',
                fontWeight: 600,
              }}
              onClick={handleConfirm}
              disabled={submitting}
            >
              {submitting
                ? 'Processing...'
                : isSoftDelete
                ? 'Confirm Order Cancellation'
                : 'Confirm Delete Order'}
            </button>
          )}
        </div>
      </div>
    </Modal>
  )
}
