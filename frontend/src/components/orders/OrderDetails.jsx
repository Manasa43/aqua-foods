/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { fetchOrderDetailsApi } from '../../services/api'
import Modal from '../common/Modal'
import Status from '../common/Status'
import {
  formatMovementType,
  formatOrderStatusLabel,
  formatQuantity,
  isReservationMovement,
} from '../../utils/helpers'

const normalizePaymentStatus = (invoice) => {
  if (!invoice) return 'Unpaid'
  const s = String(invoice.status || '').toUpperCase()
  if (s === 'PAID') return 'Paid'
  if (s === 'PARTIALLY_PAID') return 'Partially Paid'
  if (s === 'OPEN' || s === 'UNPAID') return 'Unpaid'
  const total = Number(invoice.total_amount || 0)
  const paid = Number(invoice.paid_amount || 0)
  if (paid >= total && total > 0) return 'Paid'
  if (paid > 0) return 'Partially Paid'
  return 'Unpaid'
}

const normalizeSyncStatus = (status, qboId) => {
  const s = String(status || '').toUpperCase()
  if (s === 'SYNCED' || qboId) return 'Synced'
  if (s === 'FAILED') return 'Failed'
  return 'Pending'
}

const normalizeEmailStatus = (status) => {
  if (!status) return 'Not Sent'
  const s = String(status).toUpperCase()
  if (s === 'SENT') return 'Sent'
  if (s === 'FAILED') return 'Failed'
  if (s === 'SENDING') return 'Sending'
  if (s === 'NOT_SENT') return 'Not Sent'
  return status.replaceAll('_', ' ')
}

export default function OrderDetails({
  order,
  shipments = [],
  invoices = [],
  onClose,
  onReview,
  onStageShipment,
  onResubmitClick,
  onDeleteClick,
}) {
  const { user, isAdmin, isSales, isWarehouse } = useAuth()
  const linkedShipments = shipments.filter((s) => s.order_id === order.id)
  const existingShipment = linkedShipments[0]
  const linkedInvoice = invoices.find((inv) => inv.order_id === order.id || inv.id === order.invoice_id)
  const [reviewing, setReviewing] = useState(false)
  const [reviewError, setReviewError] = useState('')
  const [reviewSuccess, setReviewSuccess] = useState('')
  const [showRejectBox, setShowRejectBox] = useState(false)
  const [rejectionReason, setRejectionReason] = useState('')
  const [stockMovements, setStockMovements] = useState([])

  useEffect(() => {
    let active = true
    if (!order?.id || (order.status !== 'Approved' && order.status !== 'Cancelled')) {
      setStockMovements([])
      return undefined
    }
    fetchOrderDetailsApi(order.id)
      .then((details) => {
        if (active) {
          setStockMovements(details?.inventory_movements || [])
        }
      })
      .catch(() => {
        if (active) setStockMovements([])
      })
    return () => {
      active = false
    }
  }, [order?.id, order?.status])

  const isUnapproved =
    order.status === 'Pending' ||
    order.status === 'Pending review' ||
    order.status === 'Rejected'
  const isOwnOrder = !order.created_by || order.created_by === user?.id
  const canDeleteOrder = Boolean(
    onDeleteClick &&
      order.status !== 'Cancelled' &&
      (isAdmin || (isSales && isUnapproved && isOwnOrder))
  )

  const handleReview = async (decision, reason) => {
    setReviewError('')
    setReviewSuccess('')
    if (decision === 'reject') {
      if (!reason || !reason.trim()) {
        setReviewError('Please provide a rejection reason.')
        return
      }
    }

    setReviewing(true)
    try {
      await onReview(order.id, decision, reason ? reason.trim() : undefined)
      setShowRejectBox(false)
      setReviewSuccess(
        decision === 'approve'
          ? `Order ${order.id} approved. Stock reserved and available inventory updated.`
          : `Order ${order.id} was rejected successfully.`
      )
    } catch (err) {
      setReviewError(err.message || `Failed to ${decision} order`)
    } finally {
      setReviewing(false)
    }
  }

  return (
    <Modal title={`Order ${order.id}`} onClose={onClose}>
      <div className="detail-grid">
        <div>
          <span>Customer</span>
          <strong>{order.customer}</strong>
        </div>
        <div>
          <span>Order date</span>
          <strong>{order.date}</strong>
        </div>
        <div>
          <span>Product</span>
          <strong>{order.product}</strong>
          {order.product_id && (
            <small style={{ display: 'block', color: 'var(--muted)', fontSize: '0.75rem' }}>
              ID: {order.product_id}
            </small>
          )}
        </div>
        <div>
          <span>Warehouse</span>
          <strong>{order.warehouse}</strong>
        </div>
        <div className="full-width">
          <span>Specification</span>
          <strong>{order.specification}</strong>
        </div>
        <div>
          <span>Quantity</span>
          <strong>{formatQuantity(order.quantity)} {order.unit}</strong>
        </div>
        <div>
          <span>Unit price</span>
          <strong>USD {Number(order.price || 0).toFixed(2)}</strong>
        </div>
        <div>
          <span>Order total</span>
          <strong>USD {Number(order.total || 0).toFixed(2)}</strong>
        </div>
      </div>

      {order.status === 'Approved' && (order.invoice_id || order.approved_by || order.approved_at) && (
        <div style={{ marginTop: '16px', padding: '12px 16px', background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '8px', fontSize: '0.84rem', color: '#166534' }}>
          <strong style={{ display: 'block', marginBottom: '4px' }}>Approval &amp; Invoice Details</strong>
          {order.invoice_id && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', marginTop: '4px' }}>
              <span>Invoice: <strong>{linkedInvoice?.invoice_number || order.invoice_id}</strong></span>
              {linkedInvoice && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                  <span>· Payment:</span>
                  <Status value={normalizePaymentStatus(linkedInvoice)} />
                </span>
              )}
            </div>
          )}
          {linkedInvoice && (
            <>
              <div style={{ marginTop: '4px' }}>
                QuickBooks Sync: <strong>{normalizeSyncStatus(linkedInvoice.qbo_sync_status, linkedInvoice.qbo_invoice_id)}</strong>
                {linkedInvoice.qbo_invoice_id ? ` · QBO #${linkedInvoice.qbo_invoice_id}` : ''}
              </div>
              <div style={{ marginTop: '2px' }}>
                Email Delivery: <strong>{normalizeEmailStatus(linkedInvoice.qbo_email_status)}</strong>
                {linkedInvoice.qbo_email_status === 'SENT' && linkedInvoice.qbo_email_recipient
                  ? ` to ${linkedInvoice.qbo_email_recipient}`
                  : ''}
              </div>
              {linkedInvoice.qbo_last_error && (
                <div style={{ color: '#b91c1c', marginTop: '4px' }}>
                  Sync Issue: {linkedInvoice.qbo_last_error}
                </div>
              )}
            </>
          )}
          {order.approved_by && <div style={{ marginTop: '4px' }}>Approved By: {order.approved_by}</div>}
          {order.approved_at && <div>Approved At: {new Date(order.approved_at).toLocaleString()}</div>}
        </div>
      )}

      {/* Stock Transaction History for this order */}
      {stockMovements.length > 0 && (
        <div style={{ marginTop: '16px', padding: '12px 16px', background: '#f8fafc', border: '1px solid #cbd5e1', borderRadius: '8px', fontSize: '0.82rem' }}>
          <strong style={{ display: 'block', marginBottom: '8px', color: '#0f172a' }}>
            Stock Transaction History
          </strong>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            {stockMovements.map((mov) => {
              const delta = Number(mov.quantity_delta || 0)
              const isReserveEvt = isReservationMovement(mov.movement_type)
              const deltaLabel = `${delta > 0 ? '+' : ''}${formatQuantity(delta)} ${order.unit || 'kg'}`
              const balanceTypeLabel = isReserveEvt ? 'Reserved' : 'On Hand'
              return (
                <div
                  key={mov.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: '8px',
                    padding: '6px 10px',
                    background: '#ffffff',
                    border: '1px solid #e2e8f0',
                    borderRadius: '6px',
                  }}
                >
                  <div>
                    <strong>{formatMovementType(mov.movement_type)}</strong>
                    <span style={{ color: 'var(--muted)', marginLeft: '8px' }}>
                      Product: {mov.product_id} &bull; Order: {mov.order_id}
                    </span>
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    <strong style={{ color: isReserveEvt ? '#0284c7' : delta < 0 ? '#b91c1c' : '#047857' }}>
                      {deltaLabel}
                    </strong>
                    <span style={{ color: 'var(--muted)', marginLeft: '8px' }}>
                      ({balanceTypeLabel}: {formatQuantity(mov.quantity_before)} &rarr; {formatQuantity(mov.quantity_after)} {order.unit || 'kg'})
                    </span>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Linked Shipment Information */}
      {order.status === 'Approved' && (
        linkedShipments.length > 0 ? (
          <div style={{ marginTop: '16px', padding: '14px 16px', background: '#f0f9ff', border: '1px solid #bae6fd', borderRadius: '8px', fontSize: '0.84rem' }}>
            <strong style={{ display: 'block', color: '#0369a1', marginBottom: '8px', fontSize: '0.86rem' }}>
              📦 Linked Shipment Details
            </strong>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {linkedShipments.map((shp) => (
                <div key={shp.id} style={{ background: '#ffffff', border: '1px solid #e0f2fe', borderRadius: '6px', padding: '10px 12px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                    <div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--muted)', marginRight: '6px' }}>Shipment ID:</span>
                      <strong style={{ color: 'var(--ink)' }}>{shp.id}</strong>
                    </div>
                    <Status value={shp.status || 'Ordered'} />
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '8px', fontSize: '0.82rem' }}>
                    <div>
                      <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.72rem' }}>Carrier</span>
                      <strong>{shp.carrier || 'Pending assignment'}</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.72rem' }}>Tracking Number</span>
                      <strong>{shp.tracking_number || 'Pending carrier assignment'}</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--muted)', display: 'block', fontSize: '0.72rem' }}>Estimated Delivery (ETA)</span>
                      <strong>{shp.eta || 'Pending scheduling'}</strong>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div style={{ marginTop: '16px', padding: '12px 16px', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: '8px', fontSize: '0.84rem', color: 'var(--muted)' }}>
            <strong>📦 Shipment Details:</strong> No shipment linked to this order yet.
            {isWarehouse && ' Ready for fulfillment staging.'}
          </div>
        )
      )}

      {order.status === 'Rejected' && (
        <div style={{ marginTop: '16px', padding: '12px 16px', background: '#fef2f2', border: '1px solid #fecaca', borderRadius: '8px' }}>
          <strong style={{ color: '#991b1b', display: 'block', fontSize: '0.85rem', marginBottom: '4px' }}>
            ⚠️ Rejection Reason from Administration:
          </strong>
          <span style={{ color: '#7f1d1d', fontSize: '0.88rem' }}>
            {order.rejection_reason || 'Administrative review rejection'}
          </span>
        </div>
      )}

      {showRejectBox && (
        <div style={{ marginTop: '16px', padding: '14px', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: '8px' }}>
          <label htmlFor="modalRejectionReason" style={{ display: 'block', fontWeight: 600, fontSize: '0.85rem', color: '#1e293b', marginBottom: '6px' }}>
            Rejection Reason (Required) <span style={{ color: '#b91c1c' }}>*</span>
          </label>
          <textarea
            id="modalRejectionReason"
            rows={3}
            value={rejectionReason}
            onChange={(e) => setRejectionReason(e.target.value)}
            placeholder="Specify reason for rejection..."
            style={{
              width: '100%',
              padding: '8px 10px',
              borderRadius: '6px',
              border: '1px solid #cfd9d7',
              fontSize: '0.85rem',
              boxSizing: 'border-box',
            }}
          />
          <div style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end', marginTop: '10px' }}>
            <button
              type="button"
              className="secondary-action"
              style={{ padding: '6px 12px', fontSize: '0.8rem' }}
              onClick={() => setShowRejectBox(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="secondary-action reject"
              style={{ padding: '6px 12px', fontSize: '0.8rem' }}
              onClick={() => handleReview('reject', rejectionReason)}
              disabled={reviewing}
            >
              {reviewing ? 'Rejecting...' : 'Confirm Rejection'}
            </button>
          </div>
        </div>
      )}

      {reviewError && (
        <div className="form-error" style={{ padding: '8px 12px', background: '#fff2f0', borderRadius: '6px', marginTop: '14px', marginBottom: '14px' }}>
          {reviewError}
        </div>
      )}

      {reviewSuccess && (
        <div style={{ padding: '10px 14px', background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '6px', color: '#166534', fontSize: '0.86rem', marginTop: '14px', marginBottom: '14px' }}>
          ✓ {reviewSuccess}
        </div>
      )}

      <div className="review-bar" style={{ marginTop: '20px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Status value={order.status} label={formatOrderStatusLabel(order.status)} />
          {canDeleteOrder && (
            <button
              type="button"
              className="secondary-action reject"
              style={{
                background: '#fff',
                color: '#dc2626',
                borderColor: '#fca5a5',
                fontSize: '0.8rem',
                padding: '5px 10px',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
              }}
              onClick={() => onDeleteClick(order)}
              title={order.status === 'Approved' ? 'Cancel this approved order' : 'Delete this order'}
            >
              🗑️ {order.status === 'Approved' ? 'Cancel Order' : 'Delete Order'}
            </button>
          )}
        </div>

        {(order.status === 'Pending' || order.status === 'Pending review') && (
          <div>
            {isAdmin ? (
              <div style={{ display: 'flex', gap: '10px' }}>
                <button
                  type="button"
                  className="secondary-action reject"
                  onClick={() => setShowRejectBox(true)}
                  disabled={reviewing}
                >
                  Reject
                </button>
                <button
                  type="button"
                  className="primary-action"
                  onClick={() => handleReview('approve')}
                  disabled={reviewing}
                >
                  {reviewing ? 'Processing...' : 'Approve order'}
                </button>
              </div>
            ) : (
              <span
                style={{
                  fontSize: '0.78rem',
                  color: 'var(--muted)',
                  background: '#f2f5f4',
                  padding: '6px 12px',
                  borderRadius: '6px',
                  border: '1px solid #dce4e2',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                }}
              >
                <span>🔒</span> Awaiting Admin Approval
              </span>
            )}
          </div>
        )}

        {order.status === 'Rejected' && onResubmitClick && (isAdmin || isSales) && (
          <button
            type="button"
            className="primary-action"
            onClick={() => {
              onClose()
              onResubmitClick(order)
            }}
          >
            Correct & Resubmit Order &rarr;
          </button>
        )}

        {order.status === 'Approved' && isWarehouse && onStageShipment && !existingShipment && (
          <button
            type="button"
            className="primary-action"
            onClick={() => onStageShipment(order)}
          >
            Create Shipment &rarr;
          </button>
        )}
      </div>
    </Modal>
  )
}
