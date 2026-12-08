/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import Status from '../common/Status'
import { formatQuantity } from '../../utils/helpers'

const normalizeQboSyncStatus = (syncStatus, qboId) => {
  const s = String(syncStatus || '').toUpperCase()
  if (s === 'SYNCED' || qboId) return 'Synced'
  if (s === 'FAILED') return 'Failed'
  return 'Pending'
}

const normalizeEmailStatus = (emailStatus) => {
  if (!emailStatus) return null
  const s = String(emailStatus).toUpperCase()
  if (s === 'SENT') return 'Sent'
  if (s === 'FAILED') return 'Failed'
  if (s === 'SENDING') return 'Sending'
  if (s === 'NOT_SENT') return 'Not Sent'
  return emailStatus.replaceAll('_', ' ')
}

const normalizePaymentStatus = (invoice) => {
  if (!invoice) return null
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

export default function OrderTable({
  orders = [],
  invoices = [],
  onOrderClick,
  onNewOrder,
  onDeleteOrderClick,
}) {
  const { user, isAdmin, isSales, isWarehouse } = useAuth()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const todayStr = new Date().toISOString().slice(0, 10)

  const [filter, setFilter] = useState(() => {
    const requested = location.state?.filter || searchParams.get('filter')
    if (requested && !isWarehouse) return requested
    return isWarehouse ? 'approved' : 'all'
  })

  // Synchronize filter and deep linked order selection from router location
  useEffect(() => {
    const requestedFilter = location.state?.filter || searchParams.get('filter')
    if (requestedFilter) {
      if (!isWarehouse || requestedFilter === 'approved') {
        setFilter(requestedFilter)
      }
    }
    const requestedOrderId = location.state?.orderId || searchParams.get('orderId')
    if (requestedOrderId && onOrderClick && orders.length > 0) {
      const match = orders.find((o) => o.id === requestedOrderId)
      if (match) {
        onOrderClick(match)
      }
    }
  }, [location.state, searchParams, isWarehouse, orders, onOrderClick])

  // For Warehouse, strictly show only Approved orders (exclude Pending review and Rejected)
  // For Salesperson, only actual orders created by this salesperson (or existing commercial orders)
  const accessibleOrders = isWarehouse
    ? orders.filter((o) => o.status === 'Approved')
    : isSales
    ? orders.filter((o) => !o.created_by || o.created_by === user?.id)
    : orders

  const isPendingStatus = (status) => status === 'Pending' || status === 'Pending review'

  const filteredOrders = accessibleOrders.filter((order) => {
    if (filter === 'pending') return isPendingStatus(order.status)
    if (filter === 'approved') return order.status === 'Approved'
    if (filter === 'rejected') return order.status === 'Rejected'
    if (filter === 'today') return String(order.date || '').slice(0, 10) === todayStr
    return true
  })

  const pendingCount = accessibleOrders.filter((o) => isPendingStatus(o.status)).length
  const approvedCount = accessibleOrders.filter((o) => o.status === 'Approved').length
  const rejectedCount = accessibleOrders.filter((o) => o.status === 'Rejected').length
  const todayCount = accessibleOrders.filter((o) => String(o.date || '').slice(0, 10) === todayStr).length

  const canCreateOrder = isAdmin || isSales

  const getOrderInvoice = (order) => {
    if (!order || !invoices || invoices.length === 0) return null
    return (
      invoices.find(
        (inv) =>
          (order.invoice_id && inv.id === order.invoice_id) ||
          inv.order_id === order.id
      ) || null
    )
  }

  return (
    <section className="data-section">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 24px', borderBottom: '1px solid var(--line)', background: '#fafcfb' }}>
        <div style={{ display: 'flex', gap: '8px' }}>
          {/* For Warehouse, consolidate to a single view by omitting the redundant "All Orders" tab */}
          {!isWarehouse && (
            <button
              type="button"
              className={`quiet-button ${filter === 'all' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'all' ? '#0284c7' : '#ffffff',
                color: filter === 'all' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'all' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setFilter('all')}
            >
              All Orders ({accessibleOrders.length})
            </button>
          )}

          {!isWarehouse && (
            <button
              type="button"
              className={`quiet-button ${filter === 'today' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'today' ? '#0d9488' : '#ffffff',
                color: filter === 'today' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'today' ? '#0d9488' : 'var(--line)',
              }}
              onClick={() => setFilter('today')}
            >
              Today&apos;s Orders ({todayCount})
            </button>
          )}

          {(isAdmin || isSales) && (
            <button
              type="button"
              className={`quiet-button ${filter === 'pending' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'pending' ? '#f59e0b' : '#ffffff',
                color: filter === 'pending' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'pending' ? '#f59e0b' : 'var(--line)',
              }}
              onClick={() => setFilter('pending')}
            >
              Pending Approval ({pendingCount})
            </button>
          )}

          {(isAdmin || isWarehouse) && (
            <button
              type="button"
              className={`quiet-button ${filter === 'approved' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'approved' ? '#0d9488' : '#ffffff',
                color: filter === 'approved' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'approved' ? '#0d9488' : 'var(--line)',
              }}
              onClick={() => setFilter('approved')}
            >
              {isWarehouse ? `Approved for Warehouse (${accessibleOrders.length})` : `Approved for Warehouse (${approvedCount})`}
            </button>
          )}

          {(isAdmin || isSales) && (
            <button
              type="button"
              className={`quiet-button ${filter === 'rejected' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'rejected' ? '#dc2626' : '#ffffff',
                color: filter === 'rejected' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'rejected' ? '#dc2626' : 'var(--line)',
              }}
              onClick={() => setFilter('rejected')}
            >
              Rejected ({rejectedCount})
            </button>
          )}
        </div>

        {canCreateOrder && onNewOrder && (
          <button
            type="button"
            className="primary-action"
            style={{ padding: '8px 14px', fontSize: '0.82rem' }}
            onClick={onNewOrder}
          >
            + New Order
          </button>
        )}
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Order</th>
              <th>Customer</th>
              <th>Product and specification</th>
              <th>Warehouse</th>
              <th>Total</th>
              <th>Status</th>
              <th>Financial Status</th>
              {(isAdmin || isSales) && <th>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {filteredOrders.length === 0 ? (
              <tr>
                <td colSpan={(isAdmin || isSales) ? 8 : 7} style={{ textAlign: 'center', padding: '36px', color: 'var(--muted)' }}>
                  No orders found for this view.
                </td>
              </tr>
            ) : (
              filteredOrders.map((order) => {
                const invoice = getOrderInvoice(order)
                const syncStatus = invoice ? normalizeQboSyncStatus(invoice.qbo_sync_status, invoice.qbo_invoice_id) : null
                const emailStatus = invoice ? normalizeEmailStatus(invoice.qbo_email_status) : null
                const paymentStatus = invoice ? normalizePaymentStatus(invoice) : null

                return (
                  <tr className="clickable-row" key={order.id} onClick={() => onOrderClick(order)}>
                    <td>
                      <strong>{order.id}</strong>
                      <span>{order.date}</span>
                    </td>
                    <td>{order.customer}</td>
                    <td>
                      <strong>{order.product}</strong>
                      <span className="specification">
                        {order.specification} / {formatQuantity(order.quantity)} {order.unit}
                      </span>
                    </td>
                    <td>{order.warehouse}</td>
                    <td>
                      <strong>USD {Number(order.total || 0).toFixed(2)}</strong>
                      <span>USD {Number(order.price || 0).toFixed(2)} / {order.unit}</span>
                    </td>
                    <td>
                      <Status
                        value={order.status}
                        label={order.status === 'Pending' ? 'Pending Approval' : order.status}
                      />
                      {order.status === 'Approved' && order.invoice_id && (
                        <span
                          style={{
                            display: 'block',
                            fontSize: '0.72rem',
                            color: '#0f766e',
                            marginTop: '3px',
                          }}
                        >
                          Invoice: {order.invoice_id}
                        </span>
                      )}
                      {order.status === 'Rejected' && order.rejection_reason && (
                        <span
                          style={{
                            display: 'block',
                            fontSize: '0.72rem',
                            color: '#b91c1c',
                            marginTop: '3px',
                            maxWidth: '180px',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                          }}
                          title={order.rejection_reason}
                        >
                          Reason: {order.rejection_reason}
                        </span>
                      )}
                    </td>
                    <td>
                      {invoice ? (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', alignItems: 'flex-start' }}>
                          <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap', alignItems: 'center' }}>
                            {syncStatus && (
                              <span title={`QuickBooks Sync: ${syncStatus}`}>
                                <Status value={syncStatus} />
                              </span>
                            )}
                            {paymentStatus && (
                              <span title={`Payment: ${paymentStatus}`}>
                                <Status value={paymentStatus} />
                              </span>
                            )}
                          </div>
                          {emailStatus && (
                            <span
                              style={{
                                fontSize: '0.72rem',
                                color: emailStatus === 'Sent' ? '#059669' : emailStatus === 'Failed' ? '#dc2626' : 'var(--muted)',
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: '3px',
                              }}
                            >
                              <span>Email:</span> <strong>{emailStatus}</strong>
                            </span>
                          )}
                        </div>
                      ) : (
                        <span style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>—</span>
                      )}
                    </td>
                    {(isAdmin || isSales) && (
                      <td onClick={(e) => e.stopPropagation()}>
                        {((isAdmin && order.status !== 'Cancelled') ||
                          (isSales &&
                            (isPendingStatus(order.status) || order.status === 'Rejected') &&
                            order.status !== 'Cancelled' &&
                            (!order.created_by || order.created_by === user?.id))) && onDeleteOrderClick ? (
                          <button
                            type="button"
                            className="quiet-button"
                            style={{
                              padding: '4px 10px',
                              fontSize: '0.75rem',
                              color: '#dc2626',
                              borderColor: '#fca5a5',
                              background: '#ffffff',
                              borderRadius: '4px',
                              cursor: 'pointer',
                              whiteSpace: 'nowrap',
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '4px',
                            }}
                            onClick={() => onDeleteOrderClick(order)}
                            title={order.status === 'Approved' ? 'Cancel this approved order' : 'Delete this order'}
                          >
                            <span>🗑️</span> {order.status === 'Approved' ? 'Cancel' : 'Delete'}
                          </button>
                        ) : (
                          <span style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>—</span>
                        )}
                      </td>
                    )}
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
