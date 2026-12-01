

/* eslint-disable react/prop-types */
import { useState } from 'react'
import Modal from '../common/Modal'
import {
  SHIPMENT_STAGES,
  getNextShipmentStage,
  isShipmentDelivered,
  normalizeShipmentStage,
} from '../../utils/shipments'

export default function ShipmentModal({
  shipment,
  approvedOrders = [],
  initialOrderId = '',
  onClose,
  onSave,
}) {
  const isEditing = Boolean(shipment)
  const currentStage = isEditing ? normalizeShipmentStage(shipment.status) : 'Ordered'
  const nextStage = isEditing ? getNextShipmentStage(currentStage) : null
  const isLockedDelivered = isEditing && isShipmentDelivered(currentStage)

  const resolvedInitialOrderId =
    shipment?.order_id ||
    (initialOrderId && approvedOrders.some((o) => o.id === initialOrderId)
      ? initialOrderId
      : approvedOrders[0]?.id || '')

  const initialOrder = approvedOrders.find((o) => o.id === resolvedInitialOrderId)

  const [orderId, setOrderId] = useState(resolvedInitialOrderId)
  const [carrier, setCarrier] = useState(shipment?.carrier || '')
  const [trackingNumber, setTrackingNumber] = useState(shipment?.tracking_number || '')
  const [eta, setEta] = useState(shipment?.eta || '')
  const [status, setStatus] = useState(currentStage)
  const [eventTitle, setEventTitle] = useState('')
  const [eventLocation, setEventLocation] = useState(
    shipment?.warehouse || initialOrder?.warehouse || ''
  )
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (isLockedDelivered) return
    setError('')
    setSaving(true)

    try {
      if (isEditing) {
        await onSave({
          id: shipment.id,
          status,
          carrier,
          tracking_number: trackingNumber,
          eta,
          event_title: eventTitle.trim() || undefined,
          event_location: eventLocation.trim() || undefined,
        })
      } else {
        if (!orderId) {
          throw new Error('Please select an approved order to fulfill')
        }
        await onSave({
          order_id: orderId,
          carrier,
          tracking_number: trackingNumber,
          eta,
          warehouse: eventLocation || undefined,
        })
      }
      onClose()
    } catch (err) {
      setError(err.message || 'Failed to save shipment details')
    } finally {
      setSaving(false)
    }
  }

  const allowedStages = nextStage ? [currentStage, nextStage] : [currentStage]

  return (
    <Modal
      title={isEditing ? `Update Shipment ${shipment.id}` : 'Create Shipment'}
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="form-grid">
        {error && <div className="full-width form-error">{error}</div>}
        {isLockedDelivered && (
          <div className="full-width form-error" style={{ background: '#f0fdfa', color: '#0f766e', borderColor: '#99f6e4' }}>
            This shipment is Delivered and locked. No further changes are permitted.
          </div>
        )}

        {!isEditing ? (
          <div className="full-width">
            <label htmlFor="order_id">Select Approved Order to Fulfill</label>
            <select
              id="order_id"
              value={orderId}
              onChange={(e) => {
                setOrderId(e.target.value)
                const selected = approvedOrders.find((o) => o.id === e.target.value)
                if (selected?.warehouse) {
                  setEventLocation(selected.warehouse)
                }
              }}
              style={{
                display: 'block',
                width: '100%',
                marginTop: '7px',
                padding: '11px 12px',
                border: '1px solid #cfd9d7',
                borderRadius: '7px',
                background: '#fff',
              }}
              required
            >
              {approvedOrders.length === 0 ? (
                <option value="">No approved orders available</option>
              ) : (
                approvedOrders.map((ord) => (
                  <option key={ord.id} value={ord.id}>
                    {ord.id} &bull; {ord.customer} &bull; {ord.product} ({ord.quantity} {ord.unit})
                  </option>
                ))
              )}
            </select>
          </div>
        ) : (
          <div className="full-width">
            <label>Order Reference & Customer</label>
            <p style={{ margin: '6px 0 0', fontWeight: 700, color: 'var(--ink)' }}>
              {shipment.order_id} &bull; {shipment.customer}
            </p>
          </div>
        )}

        <div>
          <label htmlFor="carrier">Carrier</label>
          <input
            id="carrier"
            type="text"
            value={carrier}
            onChange={(e) => setCarrier(e.target.value)}
            placeholder="e.g. ColdChain Express (or leave unassigned)"
          />
        </div>

        <div>
          <label htmlFor="tracking_number">Tracking Number</label>
          <input
            id="tracking_number"
            type="text"
            value={trackingNumber}
            onChange={(e) => setTrackingNumber(e.target.value)}
            placeholder="e.g. TRK-12345 (or leave unassigned)"
          />
        </div>

        <div>
          <label htmlFor="eta">Estimated Delivery (ETA)</label>
          <input
            id="eta"
            type="text"
            value={eta}
            onChange={(e) => setEta(e.target.value)}
            placeholder="YYYY-MM-DD (or leave unassigned)"
          />
        </div>

        <div>
          <label htmlFor="status">Shipment Stage</label>
          {isEditing ? (
            <select
              id="status"
              value={status}
              disabled={isLockedDelivered}
              onChange={(e) => setStatus(e.target.value)}
              style={{
                display: 'block',
                width: '100%',
                marginTop: '7px',
                padding: '11px 12px',
                border: '1px solid #cfd9d7',
                borderRadius: '7px',
                background: isLockedDelivered ? '#f1f5f9' : '#fff',
              }}
            >
              {allowedStages.map((stage) => (
                <option key={stage} value={stage}>
                  {stage === currentStage ? `${stage} (Current)` : `Advance to ${stage}`}
                </option>
              ))}
            </select>
          ) : (
            <input
              id="status"
              type="text"
              value="Ordered"
              readOnly
              disabled
              style={{ background: '#f1f5f9', fontWeight: 600 }}
            />
          )}
          <small style={{ display: 'block', marginTop: '4px', color: 'var(--muted)' }}>
            Sequence: {SHIPMENT_STAGES.join(' \u2192 ')}
          </small>
        </div>

        {isEditing && (
          <>
            <div className="full-width" style={{ marginTop: '12px' }}>
              <strong style={{ display: 'block', fontSize: '0.85rem', color: 'var(--ink)' }}>
                Add Tracking Timeline Milestone
              </strong>
            </div>
            <div>
              <label htmlFor="eventTitle">Milestone Event</label>
              <input
                id="eventTitle"
                type="text"
                value={eventTitle}
                onChange={(e) => setEventTitle(e.target.value)}
                placeholder="e.g. Departed cold store hub"
              />
            </div>
            <div>
              <label htmlFor="eventLocation">Location</label>
              <input
                id="eventLocation"
                type="text"
                value={eventLocation}
                onChange={(e) => setEventLocation(e.target.value)}
                placeholder="e.g. Chennai Central Cold Hub"
              />
            </div>
          </>
        )}

        <div className="full-width modal-actions" style={{ marginTop: '16px' }}>
          <button type="button" className="secondary-action" onClick={onClose} disabled={saving}>
            Cancel
          </button>
          {!isLockedDelivered && (
            <button
              type="submit"
              className="primary-action"
              disabled={saving || (!isEditing && approvedOrders.length === 0)}
            >
              {saving ? 'Saving...' : isEditing ? 'Update Shipment' : 'Create Shipment'}
            </button>
          )}
        </div>
      </form>
    </Modal>
  )
}
