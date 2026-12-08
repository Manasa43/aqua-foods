/* eslint-disable react/prop-types */
import { useState } from 'react'
import SectionHeader from '../common/SectionHeader'
import Status from '../common/Status'
import { formatQuantity } from '../../utils/helpers'
import { getNextShipmentStage, isShipmentDelivered } from '../../utils/shipments'

export default function ShipmentTable({
  shipments,
  onUpdateShipment,
  onAdvanceShipment,
  onNewShipment,
  canManageShipment = false,
}) {
  const [advancingId, setAdvancingId] = useState('')
  const [advanceError, setAdvanceError] = useState('')

  const handleAdvance = async (shipment) => {
    if (!onAdvanceShipment) return
    setAdvanceError('')
    setAdvancingId(shipment.id)
    try {
      await onAdvanceShipment(shipment)
    } catch (err) {
      setAdvanceError(err.message || `Failed to advance shipment ${shipment.id}`)
    } finally {
      setAdvancingId('')
    }
  }

  return (
    <section className="data-section">
      <SectionHeader
        count={shipments.length}
        alert="Tracking refreshes with live events"
        action={canManageShipment && onNewShipment ? { label: 'Create Shipment', onClick: () => onNewShipment() } : undefined}
      />
      {advanceError && (
        <div className="form-error" style={{ marginBottom: '14px' }}>
          {advanceError}
        </div>
      )}
      <div className="shipment-list">
        {shipments.length === 0 ? (
          <div className="empty-state" style={{ padding: '36px', textAlign: 'center', color: 'var(--muted)' }}>
            No shipments recorded.
          </div>
        ) : (
          shipments.map((shipment) => (
            <article className="shipment-card" key={shipment.id}>
              <div className="shipment-summary">
                <div>
                  <span className="muted-code">
                    Shipment: {shipment.id || 'Not assigned'} &bull; Order: {shipment.order_id || 'Not assigned'}
                  </span>
                  <h2>{shipment.customer || 'Not assigned'}</h2>
                  <p style={{ margin: '4px 0', fontSize: '0.85rem', color: '#334155' }}>
                    <strong>Product:</strong> {shipment.product || 'Not assigned'} &bull;{' '}
                    <strong>Quantity:</strong>{' '}
                    {shipment.quantity ? `${formatQuantity(shipment.quantity)} ${shipment.unit || ''}` : 'Not assigned'}
                    {Number(shipment.delivered_quantity || 0) > 0 && shipment.quantity && (
                      <>
                        {' '}&bull; <strong>Delivered:</strong>{' '}
                        {formatQuantity(shipment.delivered_quantity)} / {formatQuantity(shipment.quantity)} {shipment.unit || ''}
                      </>
                    )}
                  </p>
                  <p style={{ margin: '4px 0', fontSize: '0.85rem', color: '#475569' }}>
                    <strong>Warehouse:</strong> {shipment.warehouse || 'Not assigned'} &bull;{' '}
                    <strong>Carrier:</strong> {shipment.carrier || 'Not assigned'} &bull;{' '}
                    <strong>Tracking:</strong>{' '}
                    <span style={{ fontFamily: 'monospace', color: shipment.tracking_number ? '#0284c7' : '#64748b' }}>
                      {shipment.tracking_number || 'Not assigned'}
                    </span>
                  </p>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '8px' }}>
                  <Status value={shipment.status || 'Not assigned'} />
                  <strong className="eta">ETA: {shipment.eta || 'Not assigned'}</strong>
                  {canManageShipment && !isShipmentDelivered(shipment.status) && (
                    <div style={{ display: 'flex', gap: '6px', marginTop: '4px', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                      {onAdvanceShipment && getNextShipmentStage(shipment.status) && (
                        <button
                          type="button"
                          className="primary-action"
                          style={{ fontSize: '0.75rem', padding: '5px 10px' }}
                          disabled={advancingId === shipment.id}
                          onClick={() => handleAdvance(shipment)}
                        >
                          {advancingId === shipment.id
                            ? 'Advancing...'
                            : `Advance to ${getNextShipmentStage(shipment.status)}`}
                        </button>
                      )}
                      {onUpdateShipment && (
                        <button
                          type="button"
                          className="quiet-button"
                          style={{ fontSize: '0.75rem', padding: '5px 9px' }}
                          onClick={() => onUpdateShipment(shipment)}
                        >
                          Edit details
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div className="timeline">
                {(shipment.events || []).map((event, idx) => (
                  <div className="timeline-event" key={`${event.date}-${idx}`}>
                    <span className="timeline-dot" />
                    <div>
                      <strong>{event.title}</strong>
                      <span>
                        {event.location} · {event.date}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </article>
          ))
        )}
      </div>
    </section>
  )
}
