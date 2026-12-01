/* eslint-disable react/prop-types */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import {
  getQboStatusApi,
  syncAllCustomersToQboApi,
  syncSingleCustomerToQboApi,
} from '../../services/api'
import SectionHeader from '../common/SectionHeader'
import Status from '../common/Status'
import CustomerModal from './CustomerModal'
import QboCustomersModal from './QboCustomersModal'

export default function CustomerTable({ customers, onCustomersSynced, onCustomerAdded }) {
  const { isAdmin, isSales } = useAuth()

  const [qboStatus, setQboStatus] = useState({
    loading: false,
    connected: false,
    realmId: null,
    error: '',
  })
  const [syncingAll, setSyncingAll] = useState(false)
  const [syncingIds, setSyncingIds] = useState({})
  const [notification, setNotification] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')
  const [batchSummary, setBatchSummary] = useState(null)
  const [rowResults, setRowResults] = useState({})
  const [showQboModal, setShowQboModal] = useState(false)
  const [showAddCustomerModal, setShowAddCustomerModal] = useState(false)

  // Synchronous lock to prevent duplicate simultaneous sync requests on rapid clicks
  const syncLockRef = useRef({ all: false, rows: {} })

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

  const isAnySyncRunning = syncingAll || Object.keys(syncingIds).length > 0

  const handleSyncSingle = async (customer) => {
    if (!isAdmin) return
    if (syncLockRef.current.all || syncLockRef.current.rows[customer.id]) {
      return
    }

    syncLockRef.current.rows[customer.id] = true
    setSyncingIds((prev) => ({ ...prev, [customer.id]: true }))
    setErrorMessage('')
    setNotification(null)

    try {
      const response = await syncSingleCustomerToQboApi(customer.id)
      const result = response?.data || {}

      setRowResults((prev) => ({
        ...prev,
        [customer.id]: result,
      }))

      setBatchSummary((prev) => {
        if (!prev || !Array.isArray(prev.details)) return prev
        return {
          ...prev,
          details: prev.details.map((item) =>
            item.customer_id === customer.id ? result : item
          ),
        }
      })

      if (result.status === 'synced') {
        const actionText =
          result.action === 'matched_existing' ? 'matched existing QuickBooks record' : 'created in QuickBooks'
        setNotification({
          type: 'success',
          text: `${customer.name} ${actionText} (QBO #${result.qbo_customer_id}).`,
        })
      } else if (result.status === 'already_synced') {
        setNotification({
          type: 'success',
          text: `${customer.name} is already synced and verified (QBO #${result.qbo_customer_id}).`,
        })
      } else if (result.status === 'ambiguous') {
        setNotification({
          type: 'warning',
          text: `${customer.name}: ${result.message || 'Ambiguous QuickBooks match found. Automatic linking skipped.'}`,
        })
      } else if (result.status === 'inactive_match') {
        setNotification({
          type: 'warning',
          text: `${customer.name}: ${result.message || 'Inactive QuickBooks customer found. Explicit Admin approval required.'}`,
        })
      } else if (result.status === 'failed') {
        setErrorMessage(result.error || `Failed to sync ${customer.name}.`)
      }

      if (onCustomersSynced) {
        await onCustomersSynced()
      }
    } catch (err) {
      const errData = err?.data?.data
      if (errData) {
        setRowResults((prev) => ({
          ...prev,
          [customer.id]: errData,
        }))
      }
      setErrorMessage(err?.message || `Failed to sync ${customer.name} to QuickBooks.`)
    } finally {
      delete syncLockRef.current.rows[customer.id]
      setSyncingIds((prev) => {
        const next = { ...prev }
        delete next[customer.id]
        return next
      })
    }
  }

  const handleSyncAll = async () => {
    if (!isAdmin) return
    if (syncLockRef.current.all || Object.keys(syncLockRef.current.rows).length > 0) {
      return
    }

    syncLockRef.current.all = true
    setSyncingAll(true)
    setErrorMessage('')
    setNotification(null)
    setBatchSummary(null)

    try {
      const response = await syncAllCustomersToQboApi()
      const summary = response?.data || {}
      setBatchSummary(summary)

      if (Array.isArray(summary.details)) {
        const mapped = {}
        summary.details.forEach((item) => {
          if (item?.customer_id) {
            mapped[item.customer_id] = item
          }
        })
        setRowResults((prev) => ({ ...prev, ...mapped }))
      }

      if (summary.failed > 0 || summary.ambiguous > 0 || summary.inactive_match > 0) {
        setNotification({
          type: 'warning',
          text: `Batch sync completed with attention required: ${summary.synced || 0} synced, ${summary.already_synced || 0} verified, ${summary.ambiguous || 0} ambiguous, ${summary.inactive_match || 0} inactive, ${summary.failed || 0} failed.`,
        })
      } else {
        setNotification({
          type: 'success',
          text: `All ${summary.total || 0} customers synchronized cleanly (${summary.synced || 0} newly synced, ${summary.already_synced || 0} verified).`,
        })
      }

      if (onCustomersSynced) {
        await onCustomersSynced()
      }
    } catch (err) {
      setErrorMessage(err?.message || 'Batch QuickBooks customer synchronization failed.')
    } finally {
      syncLockRef.current.all = false
      setSyncingAll(false)
    }
  }

  const customerNameById = (id) => {
    const found = customers.find((c) => c.id === id)
    return found ? found.name : id
  }

  const batchIssues = (batchSummary?.details || []).filter((item) =>
    ['failed', 'ambiguous', 'inactive_match'].includes(item?.status)
  )

  return (
    <div style={{ display: 'grid', gap: '16px' }}>
      {notification && (
        <div
          style={{
            padding: '12px 16px',
            background: notification.type === 'warning' ? '#fffbeb' : '#ecfdf5',
            border: `1px solid ${notification.type === 'warning' ? '#fde68a' : '#a7f3d0'}`,
            color: notification.type === 'warning' ? '#b45309' : '#065f46',
            borderRadius: '10px',
            fontSize: '0.85rem',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '12px',
          }}
        >
          <span>{notification.type === 'warning' ? '⚠' : '✓'} {notification.text}</span>
          <button
            type="button"
            onClick={() => setNotification(null)}
            style={{
              background: 'none',
              border: 0,
              color: 'inherit',
              cursor: 'pointer',
              fontWeight: 'bold',
            }}
            aria-label="Dismiss notification"
          >
            ✕
          </button>
        </div>
      )}

      {errorMessage && (
        <div className="alert" style={{ margin: 0 }}>
          {errorMessage}
        </div>
      )}

      {isAdmin && batchSummary && batchIssues.length > 0 && (
        <section className="data-section" style={{ marginBottom: 0 }}>
          <div className="section-toolbar">
            <div>
              <span className="record-count">Batch Sync Attention Items ({batchIssues.length})</span>
              <span className="sync-label">
                Successful records were saved; items below require Admin review
              </span>
            </div>
            <button
              type="button"
              className="quiet-button"
              onClick={() => setBatchSummary(null)}
            >
              Hide Details
            </button>
          </div>
          <div className="table-wrap">
            <table style={{ minWidth: '640px' }}>
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Outcome</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {batchIssues.map((item) => (
                  <tr key={item.customer_id}>
                    <td>
                      <strong>{customerNameById(item.customer_id)}</strong>
                      <span className="muted-code" style={{ marginTop: '4px' }}>
                        {item.customer_id}
                      </span>
                    </td>
                    <td>
                      <Status value={item.status.replace('_', ' ')} />
                    </td>
                    <td>{item.error || item.message || 'Requires manual verification.'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="data-section">
        {isAdmin ? (
          <div className="section-toolbar">
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
              <div>
                <span className="record-count">{customers.length} records</span>
                <span className="sync-label">Live operations data</span>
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
              <button
                type="button"
                className="primary-action"
                onClick={() => setShowAddCustomerModal(true)}
              >
                + Add Customer
              </button>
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
              <button
                type="button"
                className="quiet-button"
                disabled={!qboStatus.connected || qboStatus.loading}
                onClick={() => setShowQboModal(true)}
                title={
                  qboStatus.connected
                    ? 'Inspect customers stored in QuickBooks Sandbox'
                    : 'Connect QuickBooks Online first'
                }
              >
                View QBO Customers
              </button>
              <button
                type="button"
                className="primary-action"
                disabled={!qboStatus.connected || qboStatus.loading || isAnySyncRunning}
                onClick={handleSyncAll}
                title={
                  qboStatus.connected
                    ? 'Sync all AquaFoods customers to QuickBooks Sandbox'
                    : 'Connect QuickBooks Online first'
                }
              >
                {syncingAll ? 'Syncing All...' : 'Sync All to QuickBooks'}
              </button>
            </div>
          </div>
        ) : (
          <SectionHeader
            count={customers.length}
            action={
              isSales
                ? {
                    label: 'Add Customer',
                    onClick: () => setShowAddCustomerModal(true),
                  }
                : undefined
            }
          />
        )}

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Customer</th>
                <th>Primary contact</th>
                <th>Status</th>
                <th>Account ID</th>
                {isAdmin && <th>QuickBooks</th>}
                {isAdmin && <th style={{ textAlign: 'right' }}>Actions</th>}
              </tr>
            </thead>
            <tbody>
              {customers.map((customer) => {
                const isRowSyncing = Boolean(syncingIds[customer.id])
                const rowResult = rowResults[customer.id]
                const hasMappedId = Boolean(customer.qbo_customer_id)

                return (
                  <tr key={customer.id}>
                    <td>
                      <strong>{customer.name}</strong>
                      <span>{customer.email}</span>
                    </td>
                    <td>{customer.contact}</td>
                    <td>
                      <Status value={customer.status} />
                    </td>
                    <td>
                      <span className="muted-code">{customer.id}</span>
                    </td>
                    {isAdmin && (
                      <td>
                        <div style={{ display: 'grid', gap: '4px', justifyItems: 'start' }}>
                          {hasMappedId ? (
                            <>
                              <Status value="Synced" />
                              <span
                                className="muted-code"
                                title={
                                  customer.qbo_realm_id
                                    ? `Realm: ${customer.qbo_realm_id}`
                                    : undefined
                                }
                              >
                                QBO #{customer.qbo_customer_id}
                              </span>
                              {rowResult?.status === 'failed' && rowResult.error && (
                                <span style={{ fontSize: '0.74rem', color: '#dc2626', marginTop: 0 }}>
                                  {rowResult.error}
                                </span>
                              )}
                            </>
                          ) : rowResult &&
                            ['ambiguous', 'inactive_match', 'failed'].includes(rowResult.status) ? (
                            <>
                              <Status value={rowResult.status.replace('_', ' ')} />
                              <span style={{ fontSize: '0.74rem', color: '#b45309', marginTop: 0 }}>
                                {rowResult.error || rowResult.message}
                              </span>
                            </>
                          ) : (
                            <Status value="Not Synced" />
                          )}
                        </div>
                      </td>
                    )}
                    {isAdmin && (
                      <td style={{ textAlign: 'right' }}>
                        <button
                          type="button"
                          className="quiet-button"
                          disabled={!qboStatus.connected || qboStatus.loading || isAnySyncRunning}
                          onClick={() => handleSyncSingle(customer)}
                        >
                          {isRowSyncing
                            ? 'Syncing...'
                            : hasMappedId
                              ? 'Verify Sync'
                              : 'Sync to QBO'}
                        </button>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      {isAdmin && showQboModal && (
        <QboCustomersModal onClose={() => setShowQboModal(false)} />
      )}

      {(isAdmin || isSales) && showAddCustomerModal && (
        <CustomerModal
          onClose={() => setShowAddCustomerModal(false)}
          onSave={async (newCustomer) => {
            setShowAddCustomerModal(false)
            setNotification({
              type: 'success',
              text: `Customer ${newCustomer.name} (${newCustomer.id}) added successfully.`,
            })
            if (onCustomerAdded) {
              await onCustomerAdded()
            } else if (onCustomersSynced) {
              await onCustomersSynced()
            }
          }}
        />
      )}
    </div>
  )
}
