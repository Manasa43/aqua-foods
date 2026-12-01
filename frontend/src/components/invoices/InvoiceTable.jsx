/* eslint-disable react/prop-types */
import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import {
  getQboConnectUrl,
  getQboStatusApi,
  syncInvoiceToQboApi,
  syncPendingInvoicesToQboApi,
} from '../../services/api'
import SectionHeader from '../common/SectionHeader'
import Status from '../common/Status'
import ConfirmBatchSyncModal from '../common/ConfirmBatchSyncModal'

const fmtCurrency = (val, currency = 'USD') =>
  `${currency} ${Number(val || 0).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`

const fmtDate = (iso) => {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return String(iso)
  return dt.toLocaleString()
}

const getInvoicePaymentStatus = (status) => {
  const s = String(status || 'OPEN').toUpperCase()
  if (s === 'OPEN' || s === 'UNPAID') return 'Unpaid'
  if (s === 'PARTIALLY_PAID') return 'Partially Paid'
  if (s === 'PAID') return 'Paid'
  return status || 'Unpaid'
}

export default function InvoiceTable({ invoices = [], onInvoicesChanged }) {
  const { isAdmin } = useAuth()
  const [filter, setFilter] = useState('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [syncingIds, setSyncingIds] = useState({})
  const [syncingBatch, setSyncingBatch] = useState(false)
  const [showConfirmBatchModal, setShowConfirmBatchModal] = useState(false)
  const [batchModalError, setBatchModalError] = useState('')
  const [banner, setBanner] = useState(null)
  const [errorMsg, setErrorMsg] = useState('')
  const [qboStatus, setQboStatus] = useState({
    loading: false,
    connected: false,
    realmId: null,
    error: '',
  })

  const loadQboStatus = useCallback(async () => {
    if (!isAdmin) return
    setQboStatus((prev) => ({ ...prev, loading: true, error: '' }))
    try {
      const res = await getQboStatusApi()
      setQboStatus({
        loading: false,
        connected: Boolean(res?.connected),
        realmId: res?.realm_id || null,
        error: '',
      })
    } catch (err) {
      setQboStatus({
        loading: false,
        connected: false,
        realmId: null,
        error: err.message || 'Unable to verify QuickBooks connection status.',
      })
    }
  }, [isAdmin])

  useEffect(() => {
    if (isAdmin) {
      loadQboStatus()
    }
  }, [isAdmin, loadQboStatus])

  const handleConnectQuickBooks = () => {
    if (!isAdmin) return
    window.location.assign(getQboConnectUrl())
  }

  const needsAttention = (inv) =>
    inv.qbo_sync_status !== 'SYNCED' || inv.qbo_email_status !== 'SENT'

  const normalizedQuery = searchQuery.trim().toLowerCase()
  const filteredInvoices = invoices.filter((inv) => {
    if (filter === 'attention' && !needsAttention(inv)) return false
    if (filter === 'synced' && (inv.qbo_sync_status !== 'SYNCED' || inv.qbo_email_status !== 'SENT')) return false

    if (normalizedQuery) {
      const invoiceNumMatch = (inv.invoice_number || '').toLowerCase().includes(normalizedQuery)
      const orderMatch = (inv.order_id || '').toLowerCase().includes(normalizedQuery)
      const customerMatch =
        (inv.customer || '').toLowerCase().includes(normalizedQuery) ||
        (inv.customer_id || '').toLowerCase().includes(normalizedQuery)
      const qboIdMatch = (inv.qbo_invoice_id || '').toLowerCase().includes(normalizedQuery)

      if (!invoiceNumMatch && !orderMatch && !customerMatch && !qboIdMatch) {
        return false
      }
    }

    return true
  })

  const attentionCount = invoices.filter(needsAttention).length
  const syncedCount = invoices.length - attentionCount

  const handleSyncInvoice = async (invoice) => {
    if (!isAdmin || syncingBatch || syncingIds[invoice.id]) return
    setSyncingIds((prev) => ({ ...prev, [invoice.id]: true }))
    setErrorMsg('')
    setBanner(null)
    try {
      const res = await syncInvoiceToQboApi(invoice.id)
      const data = res?.data || {}
      const emailNote = data.email_sent
        ? 'and emailed to customer via QuickBooks.'
        : 'in QuickBooks.'
      setBanner({
        type: 'success',
        text: `Invoice ${invoice.invoice_number} synced (QBO #${data.qbo_invoice_id || 'linked'}) ${emailNote}`,
      })
      if (onInvoicesChanged) await onInvoicesChanged()
    } catch (err) {
      setErrorMsg(err.message || `Failed to synchronize invoice ${invoice.invoice_number}.`)
      if (isAdmin) loadQboStatus()
      if (onInvoicesChanged) await onInvoicesChanged()
    } finally {
      setSyncingIds((prev) => {
        const next = { ...prev }
        delete next[invoice.id]
        return next
      })
    }
  }

  const handleSyncPendingQueue = async () => {
    if (!isAdmin || syncingBatch) return
    setSyncingBatch(true)
    setErrorMsg('')
    setBatchModalError('')
    setBanner(null)
    try {
      const res = await syncPendingInvoicesToQboApi(25)
      const summary = res?.data || {}
      setBanner({
        type: summary.failed > 0 || summary.retried > 0 ? 'warning' : 'success',
        text: `Queue processed ${summary.processed || 0} job(s): ${summary.completed || 0} completed, ${summary.retried || 0} scheduled for retry, ${summary.failed || 0} failed.`,
      })
      setShowConfirmBatchModal(false)
      if (onInvoicesChanged) await onInvoicesChanged()
    } catch (err) {
      const msg = err.message || 'Failed to process pending QuickBooks invoice queue.'
      setBatchModalError(msg)
      setErrorMsg(msg)
      if (isAdmin) loadQboStatus()
    } finally {
      setSyncingBatch(false)
    }
  }

  return (
    <div style={{ display: 'grid', gap: '16px' }}>
      {banner && (
        <div
          style={{
            padding: '12px 16px',
            background: banner.type === 'warning' ? '#fffbeb' : '#ecfdf5',
            border: `1px solid ${banner.type === 'warning' ? '#fde68a' : '#a7f3d0'}`,
            color: banner.type === 'warning' ? '#b45309' : '#065f46',
            borderRadius: '10px',
            fontSize: '0.85rem',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '12px',
          }}
        >
          <span>{banner.type === 'warning' ? '⚠' : '✓'} {banner.text}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            style={{ background: 'none', border: 0, color: 'inherit', cursor: 'pointer', fontWeight: 'bold' }}
            aria-label="Dismiss message"
          >
            ✕
          </button>
        </div>
      )}

      {errorMsg && (
        <div
          className="alert"
          style={{
            margin: 0,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '12px',
          }}
        >
          <span>{errorMsg}</span>
          {isAdmin && errorMsg.toLowerCase().includes('not connected') && (
            <button
              type="button"
              className="primary-action"
              style={{ padding: '6px 14px', fontSize: '0.8rem' }}
              onClick={handleConnectQuickBooks}
            >
              Connect QuickBooks Sandbox
            </button>
          )}
        </div>
      )}

      <section className="data-section">
        {isAdmin ? (
          <div className="section-toolbar">
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
              <div>
                <span className="record-count">{filteredInvoices.length} records</span>
                <span className="sync-label">
                  {attentionCount} needing QuickBooks sync or email delivery
                </span>
              </div>
              {qboStatus.loading ? (
                <Status value="Pending" />
              ) : qboStatus.error ? (
                <span title={qboStatus.error}>
                  <Status value="Unavailable" />
                </span>
              ) : qboStatus.connected ? (
                <span title={qboStatus.realmId ? `Sandbox Realm: ${qboStatus.realmId}` : ''}>
                  <Status value="Connected" />
                </span>
              ) : (
                <Status value="Disconnected" />
              )}
              {qboStatus.connected && qboStatus.realmId && (
                <span className="muted-code">Realm {qboStatus.realmId}</span>
              )}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
              {qboStatus.error && (
                <button
                  type="button"
                  className="quiet-button"
                  onClick={loadQboStatus}
                  disabled={qboStatus.loading}
                >
                  Retry QBO Status
                </button>
              )}
              {!qboStatus.loading && !qboStatus.connected && (
                <button
                  type="button"
                  className="primary-action"
                  style={{ padding: '7px 14px', fontSize: '0.8rem' }}
                  onClick={handleConnectQuickBooks}
                >
                  Connect QuickBooks Sandbox
                </button>
              )}
            </div>
          </div>
        ) : (
          <SectionHeader
            count={filteredInvoices.length}
            alert="Read-only invoice & delivery status"
          />
        )}

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '12px',
            padding: '12px 24px',
            borderBottom: '1px solid var(--line)',
            background: '#fafcfb',
          }}
        >
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'all' ? '#0284c7' : '#ffffff',
                color: filter === 'all' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'all' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setFilter('all')}
            >
              All Invoices ({invoices.length})
            </button>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'attention' ? '#d97706' : '#ffffff',
                color: filter === 'attention' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'attention' ? '#d97706' : 'var(--line)',
              }}
              onClick={() => setFilter('attention')}
            >
              Pending / Failed ({attentionCount})
            </button>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filter === 'synced' ? '#0d9488' : '#ffffff',
                color: filter === 'synced' ? '#ffffff' : 'var(--ink)',
                borderColor: filter === 'synced' ? '#0d9488' : 'var(--line)',
              }}
              onClick={() => setFilter('synced')}
            >
              Synced &amp; Sent ({syncedCount})
            </button>
          </div>

          <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
            {/* Invoice Search Input */}
            <div style={{ position: 'relative', width: '260px' }}>
              <input
                type="text"
                placeholder="Search invoice # or customer..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                style={{
                  width: '100%',
                  padding: '6px 26px 6px 10px',
                  fontSize: '0.8rem',
                  border: '1px solid var(--line)',
                  borderRadius: '6px',
                  boxSizing: 'border-box',
                }}
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  style={{
                    position: 'absolute',
                    right: '6px',
                    top: '50%',
                    transform: 'translateY(-50%)',
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    fontSize: '0.8rem',
                    color: 'var(--muted)',
                    padding: '2px 4px',
                  }}
                  title="Clear search"
                  aria-label="Clear search"
                >
                  ✕
                </button>
              )}
            </div>

            {isAdmin && (
              <button
                type="button"
                className="primary-action"
                style={{ padding: '7px 14px', fontSize: '0.8rem' }}
                disabled={syncingBatch}
                onClick={() => {
                  setBatchModalError('')
                  setShowConfirmBatchModal(true)
                }}
              >
                {syncingBatch ? 'Processing Queue...' : 'Process Pending Sync Queue'}
              </button>
            )}
          </div>
        </div>

        {filteredInvoices.length === 0 ? (
          <div className="empty-state" style={{ padding: '36px', textAlign: 'center', color: 'var(--muted)' }}>
            {searchQuery ? (
              <div>
                <p style={{ margin: '0 0 10px 0' }}>No invoices found matching &ldquo;{searchQuery}&rdquo;.</p>
                <button
                  type="button"
                  className="quiet-button"
                  style={{ padding: '4px 10px', fontSize: '0.78rem' }}
                  onClick={() => setSearchQuery('')}
                >
                  Clear search
                </button>
              </div>
            ) : (
              'No invoices match the current filter. Local invoices are generated automatically when Admin approves an order.'
            )}
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Invoice / Order</th>
                  <th>Customer</th>
                  <th>Total &amp; Balance</th>
                  <th>Invoice Status</th>
                  <th>QuickBooks Sync</th>
                  <th>Email Delivery</th>
                  <th>Sync Details</th>
                  {isAdmin && <th>Actions</th>}
                </tr>
              </thead>
              <tbody>
                {filteredInvoices.map((inv) => {
                  const isBusy = Boolean(syncingIds[inv.id]) || syncingBatch
                  const syncDone = inv.qbo_sync_status === 'SYNCED'
                  const emailDone = inv.qbo_email_status === 'SENT'
                  const canRetry = isAdmin && (!syncDone || !emailDone)
                  const safeErr = inv.qbo_last_error || inv.outbox_last_error

                  return (
                    <tr key={inv.id}>
                      <td>
                        <strong>{inv.invoice_number}</strong>
                        <span className="muted-code" style={{ display: 'block', marginTop: '3px' }}>
                          Order {inv.order_id}
                        </span>
                      </td>
                      <td>
                        <strong>{inv.customer || inv.customer_id}</strong>
                        {inv.customer_email && (
                          <span style={{ display: 'block', fontSize: '0.78rem', color: 'var(--muted)' }}>
                            {inv.customer_email}
                          </span>
                        )}
                      </td>
                      <td>
                        <strong>{fmtCurrency(inv.total_amount, inv.currency)}</strong>
                        <span style={{ display: 'block', fontSize: '0.78rem', color: Number(inv.balance_due) > 0 ? '#b45309' : '#059669' }}>
                          Balance: {fmtCurrency(inv.balance_due, inv.currency)}
                        </span>
                      </td>
                      <td>
                        <Status value={getInvoicePaymentStatus(inv.status)} />
                      </td>
                      <td>
                        <Status value={inv.qbo_sync_status || 'PENDING'} />
                        {inv.qbo_invoice_id && (
                          <span className="muted-code" style={{ display: 'block', marginTop: '4px' }}>
                            QBO #{inv.qbo_invoice_id}
                          </span>
                        )}
                      </td>
                      <td>
                        <Status value={(inv.qbo_email_status || 'NOT_SENT').replaceAll('_', ' ')} />
                        {emailDone && (
                          <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)', marginTop: '3px' }}>
                            {inv.qbo_email_recipient || inv.customer_email}
                            {inv.qbo_email_sent_at ? ` · ${fmtDate(inv.qbo_email_sent_at)}` : ''}
                          </span>
                        )}
                      </td>
                      <td style={{ maxWidth: '280px' }}>
                        {safeErr ? (
                          <span style={{ color: '#b91c1c', fontSize: '0.78rem', display: 'block', lineHeight: 1.35 }}>
                            {safeErr}
                          </span>
                        ) : syncDone && emailDone ? (
                          <span style={{ color: '#059669', fontSize: '0.78rem' }}>
                            Synced {inv.qbo_synced_at ? fmtDate(inv.qbo_synced_at) : ''}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--muted)', fontSize: '0.78rem' }}>
                            Outbox: {inv.outbox_status || 'QUEUED'} ({inv.outbox_attempts || 0}/{inv.outbox_max_attempts || 5})
                          </span>
                        )}
                      </td>
                      {isAdmin && (
                        <td>
                          {canRetry ? (
                            <button
                              type="button"
                              className="quiet-button"
                              style={{ padding: '4px 8px', fontSize: '0.75rem' }}
                              disabled={isBusy}
                              onClick={() => handleSyncInvoice(inv)}
                            >
                              {isBusy ? 'Syncing...' : 'Sync to QBO'}
                            </button>
                          ) : (
                            <span style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>—</span>
                          )}
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Batch Invoice Sync Confirmation Modal */}
      <ConfirmBatchSyncModal
        isOpen={showConfirmBatchModal}
        title="Confirm Batch Invoice Synchronization"
        category="QuickBooks Invoices"
        description="This will execute a batch worker pass processing up to 25 pending commercial invoices through the QuickBooks Online outbox queue."
        impactDetails={[
          `${attentionCount} invoice(s) currently require synchronization or delivery email.`,
          'Generates official DocNumbers and connects commercial line items to QuickBooks Sandbox.',
          'Sends automated invoice PDF delivery emails to client billing contacts upon synchronization.',
          'Updates invoice status to SYNCED and clears processed jobs from the retry outbox.',
        ]}
        confirmLabel="Confirm & Process Queue"
        isLoading={syncingBatch}
        error={batchModalError}
        onConfirm={handleSyncPendingQueue}
        onCancel={() => {
          if (!syncingBatch) {
            setBatchModalError('')
            setShowConfirmBatchModal(false)
          }
        }}
      />
    </div>
  )
}
