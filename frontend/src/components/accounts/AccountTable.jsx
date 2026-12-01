/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { syncQboPaymentsApi, syncSingleQboPaymentApi } from '../../services/api'
import SectionHeader from '../common/SectionHeader'
import Status from '../common/Status'
import ConfirmBatchSyncModal from '../common/ConfirmBatchSyncModal'
import PaymentModal from './PaymentModal'
import CustomerStatementModal from './CustomerStatementModal'

const fmt = (val) =>
  Number(val || 0).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })

const fmtDate = (val) => {
  if (!val) return '—'
  const d = new Date(val)
  if (Number.isNaN(d.getTime())) return String(val)
  return d.toLocaleDateString()
}

export default function AccountTable({
  accounts = [],
  payments = [],
  invoices = [],
  onPayment,
  onPaymentsSynced,
  loading = false,
  error = '',
}) {
  const { isAdmin, isSales } = useAuth()
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const [activeTab, setActiveTab] = useState(() => {
    const requested = location.state?.filter || searchParams.get('filter') || searchParams.get('tab')
    return requested === 'payments' ? 'payments' : 'accounts'
  })

  useEffect(() => {
    const requested = location.state?.filter || searchParams.get('filter') || searchParams.get('tab')
    if (requested === 'payments') {
      setActiveTab('payments')
    } else if (requested === 'accounts') {
      setActiveTab('accounts')
    }
  }, [location.state, searchParams])
  const [syncingAll, setSyncingAll] = useState(false)
  const [showConfirmPaymentSyncModal, setShowConfirmPaymentSyncModal] = useState(false)
  const [paymentSyncModalError, setPaymentSyncModalError] = useState('')
  const [syncingIds, setSyncingIds] = useState({})
  const [banner, setBanner] = useState(null)
  const [errorMsg, setErrorMsg] = useState('')
  const [selectedAccountModal, setSelectedAccountModal] = useState(null)
  const [selectedStatementAccount, setSelectedStatementAccount] = useState(null)

  // Search & Filter states
  const [accountSearch, setAccountSearch] = useState('')
  const [paymentSearch, setPaymentSearch] = useState('')
  const [paymentSourceFilter, setPaymentSourceFilter] = useState('all') // 'all' | 'quickbooks' | 'local'

  const due = (accounts || []).reduce((sum, account) => sum + (Number(account.balance) || 0), 0)

  // Filtered accounts for accounts tab
  const normalizedAccountSearch = accountSearch.trim().toLowerCase()
  const filteredAccounts = accounts.filter((acc) => {
    if (!normalizedAccountSearch) return true
    const custMatch = (acc.customer || '').toLowerCase().includes(normalizedAccountSearch)
    const idMatch = (acc.id || '').toLowerCase().includes(normalizedAccountSearch)
    const custIdMatch = (acc.customer_id || '').toLowerCase().includes(normalizedAccountSearch)
    return custMatch || idMatch || custIdMatch
  })

  // Filtered payments for payments tab
  const normalizedPaySearch = paymentSearch.trim().toLowerCase()
  const filteredPayments = payments.filter((p) => {
    const isQbo = p.source === 'QUICKBOOKS' || Boolean(p.qbo_payment_id)
    if (paymentSourceFilter === 'quickbooks' && !isQbo) return false
    if (paymentSourceFilter === 'local' && isQbo) return false

    if (normalizedPaySearch) {
      const custMatch =
        (p.customer || '').toLowerCase().includes(normalizedPaySearch) ||
        (p.customer_id || '').toLowerCase().includes(normalizedPaySearch)
      const refMatch =
        (p.reference || '').toLowerCase().includes(normalizedPaySearch) ||
        (p.id || '').toLowerCase().includes(normalizedPaySearch) ||
        (p.qbo_payment_id || '').toLowerCase().includes(normalizedPaySearch)
      const dateMatch = (p.date || '').toLowerCase().includes(normalizedPaySearch)
      const invMatch =
        (p.invoice_id || '').toLowerCase().includes(normalizedPaySearch) ||
        p.allocations?.some(
          (alc) =>
            (alc.invoice_number || '').toLowerCase().includes(normalizedPaySearch) ||
            (alc.invoice_id || '').toLowerCase().includes(normalizedPaySearch)
        )

      if (!custMatch && !refMatch && !dateMatch && !invMatch) {
        return false
      }
    }

    return true
  })

  const qboPaymentsCount = payments.filter((p) => p.source === 'QUICKBOOKS' || Boolean(p.qbo_payment_id)).length
  const localPaymentsCount = payments.length - qboPaymentsCount

  const handleSyncAllPayments = async (fullSync = false) => {
    if (!isAdmin || syncingAll) return
    setSyncingAll(true)
    setErrorMsg('')
    setPaymentSyncModalError('')
    setBanner(null)
    try {
      const res = await syncQboPaymentsApi(fullSync)
      const data = res?.data || {}
      setBanner({
        type: data.failed > 0 ? 'warning' : 'success',
        text: `QuickBooks Payment Sync: ${data.synced || 0} newly imported, ${data.already_synced || 0} already verified, ${data.updated || 0} updated, ${data.voided || 0} voided, ${data.deleted || 0} deleted${data.failed > 0 ? `, ${data.failed} failed` : ''}.`,
      })
      setShowConfirmPaymentSyncModal(false)
      if (onPaymentsSynced) await onPaymentsSynced()
      if (onPayment) await onPayment()
    } catch (err) {
      const msg = err.message || 'Failed to synchronize QuickBooks payments.'
      setPaymentSyncModalError(msg)
      setErrorMsg(msg)
    } finally {
      setSyncingAll(false)
    }
  }

  const handleSyncSinglePayment = async (qboPaymentId) => {
    if (!isAdmin || !qboPaymentId || syncingIds[qboPaymentId]) return
    setSyncingIds((prev) => ({ ...prev, [qboPaymentId]: true }))
    setErrorMsg('')
    setBanner(null)
    try {
      const res = await syncSingleQboPaymentApi(qboPaymentId)
      const data = res?.data || {}
      setBanner({
        type: 'success',
        text: `Payment #${qboPaymentId} synchronized (${data.status || 'verified'}).`,
      })
      if (onPaymentsSynced) await onPaymentsSynced()
    } catch (err) {
      setErrorMsg(err.message || `Failed to sync payment ${qboPaymentId}.`)
    } finally {
      setSyncingIds((prev) => {
        const next = { ...prev }
        delete next[qboPaymentId]
        return next
      })
    }
  }

  if (loading) {
    return (
      <div className="empty-state" style={{ padding: '60px 24px', textAlign: 'center' }}>
        <p style={{ margin: 0, color: 'var(--muted)', fontWeight: 500, fontSize: '0.95rem' }}>
          Loading customer accounts and payment history...
        </p>
      </div>
    )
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

      {(error || errorMsg) && (
        <div className="alert" style={{ margin: 0 }}>
          {error || errorMsg}
        </div>
      )}

      <section className="data-section">
        <SectionHeader
          count={activeTab === 'accounts' ? filteredAccounts.length : filteredPayments.length}
          alert={isAdmin ? `USD ${fmt(due)} total outstanding` : `USD ${fmt(due)} outstanding (assigned clients)`}
        />

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '10px',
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
                padding: '6px 14px',
                fontSize: '0.82rem',
                fontWeight: activeTab === 'accounts' ? 600 : 500,
                background: activeTab === 'accounts' ? '#0284c7' : '#ffffff',
                color: activeTab === 'accounts' ? '#ffffff' : 'var(--ink)',
                borderColor: activeTab === 'accounts' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setActiveTab('accounts')}
            >
              Customer Accounts ({accounts.length})
            </button>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '6px 14px',
                fontSize: '0.82rem',
                fontWeight: activeTab === 'payments' ? 600 : 500,
                background: activeTab === 'payments' ? '#0284c7' : '#ffffff',
                color: activeTab === 'payments' ? '#ffffff' : 'var(--ink)',
                borderColor: activeTab === 'payments' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setActiveTab('payments')}
            >
              Payment History &amp; QBO Sync ({payments.length})
            </button>
          </div>

          {isAdmin ? (
            <div style={{ display: 'flex', gap: '8px' }}>
              <button
                type="button"
                className="primary-action"
                style={{ padding: '7px 14px', fontSize: '0.8rem' }}
                disabled={syncingAll}
                onClick={() => {
                  setPaymentSyncModalError('')
                  setShowConfirmPaymentSyncModal(true)
                }}
              >
                {syncingAll ? 'Syncing Payments...' : 'Sync QuickBooks Payments'}
              </button>
            </div>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center' }}>
              <span
                style={{
                  fontSize: '0.78rem',
                  color: 'var(--muted)',
                  background: '#f1f5f9',
                  padding: '5px 10px',
                  borderRadius: '6px',
                  border: '1px solid #e2e8f0',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                }}
              >
                <span>🔒</span> Read-only customer accounts view
              </span>
            </div>
          )}
        </div>

        {/* Tab 1: Customer Accounts View */}
        {activeTab === 'accounts' ? (
          <div>
            {/* Account Search Bar */}
            <div
              style={{
                padding: '10px 24px',
                borderBottom: '1px solid var(--line)',
                background: '#ffffff',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '10px',
              }}
            >
              <div style={{ position: 'relative', width: '280px' }}>
                <input
                  type="text"
                  placeholder="Search customer account or code..."
                  value={accountSearch}
                  onChange={(e) => setAccountSearch(e.target.value)}
                  style={{
                    width: '100%',
                    padding: '6px 26px 6px 10px',
                    fontSize: '0.8rem',
                    border: '1px solid var(--line)',
                    borderRadius: '6px',
                    boxSizing: 'border-box',
                  }}
                />
                {accountSearch && (
                  <button
                    type="button"
                    onClick={() => setAccountSearch('')}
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

              <span style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
                Showing {filteredAccounts.length} of {accounts.length} accounts
              </span>
            </div>

            <div className="table-wrap">
              <table className="accounts-table">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th>Credit limit</th>
                    <th>Invoiced</th>
                    <th>Paid</th>
                    <th>Balance due</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAccounts.length === 0 ? (
                    <tr>
                      <td colSpan="6" style={{ padding: '48px 24px', textAlign: 'center', color: 'var(--muted)' }}>
                        {accountSearch ? (
                          <div>
                            <p style={{ margin: '0 0 10px 0' }}>No customer accounts matching &ldquo;{accountSearch}&rdquo;.</p>
                            <button
                              type="button"
                              className="quiet-button"
                              style={{ padding: '4px 10px', fontSize: '0.78rem' }}
                              onClick={() => setAccountSearch('')}
                            >
                              Clear search
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: '8px' }}>
                            <span style={{ fontSize: '1.8rem', opacity: 0.8 }} role="img" aria-label="accounts">💳</span>
                            <strong style={{ color: 'var(--ink)' }}>
                              {isSales ? 'No Assigned Customer Accounts' : 'No Customer Accounts Found'}
                            </strong>
                            <span style={{ fontSize: '0.85rem', maxWidth: '440px', lineHeight: 1.45 }}>
                              {isSales
                                ? 'No customer accounts found for your assigned customers. Customer accounts appear once commercial orders are created and assigned to you.'
                                : 'No customer accounts found. Customer accounts are synchronized automatically with client billing in QuickBooks.'}
                            </span>
                          </div>
                        )}
                      </td>
                    </tr>
                  ) : (
                    filteredAccounts.map((account) => {
                      const bal = Number(account.balance || 0)
                      const hasBalance = bal > 0

                      return (
                        <tr key={account.id} className={hasBalance ? 'account-row-due' : ''}>
                          <td>
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                              <div>
                                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                                  <strong className="account-customer-name">{account.customer}</strong>
                                  {/* Prominent Customer Balance Badge */}
                                  {hasBalance ? (
                                    <span
                                      className="status unpaid"
                                      style={{ fontSize: '0.72rem', padding: '2px 8px' }}
                                      title={`Outstanding Balance Due: USD ${fmt(account.balance)}`}
                                    >
                                      <span></span>Due: USD {fmt(account.balance)}
                                    </span>
                                  ) : (
                                    <span
                                      className="status paid"
                                      style={{ fontSize: '0.72rem', padding: '2px 8px' }}
                                      title="Account balance fully settled"
                                    >
                                      <span></span>Settled (USD 0.00)
                                    </span>
                                  )}
                                </div>
                                <span className="account-code-tag">{account.id}</span>
                              </div>
                              <div style={{ display: 'flex', gap: '4px' }}>
                                <button
                                  type="button"
                                  className="quiet-button"
                                  style={{ padding: '3px 8px', fontSize: '0.75rem', fontWeight: 600, color: '#0284c7' }}
                                  onClick={() => setSelectedStatementAccount(account)}
                                  title="View customer statement and ledger"
                                >
                                  Statement
                                </button>
                                <button
                                  type="button"
                                  className="quiet-button"
                                  style={{ padding: '3px 7px', fontSize: '0.75rem' }}
                                  onClick={() => setSelectedAccountModal(account)}
                                  title="View QuickBooks payment details"
                                >
                                  QBO Info
                                </button>
                              </div>
                            </div>
                          </td>
                          <td>
                            <span className="table-amount">USD {fmt(account.credit_limit)}</span>
                          </td>
                          <td>
                            <span className="table-amount">USD {fmt(account.invoiced)}</span>
                          </td>
                          <td>
                            <span className="table-amount table-amount-paid">
                              USD {fmt(account.paid)}
                            </span>
                          </td>
                          <td>
                            <div className="balance-cell-content">
                              <strong className={hasBalance ? 'due-amount' : 'cleared-amount'}>
                                USD {fmt(bal)}
                              </strong>
                              {hasBalance ? (
                                <span
                                  style={{
                                    display: 'inline-block',
                                    fontSize: '0.72rem',
                                    color: '#b45309',
                                    background: '#fffbeb',
                                    border: '1px solid #fde68a',
                                    borderRadius: '4px',
                                    padding: '2px 6px',
                                    marginTop: '4px',
                                  }}
                                  title="Customer pays in QuickBooks; AquaFoods synchronizes balances automatically."
                                >
                                  Pay via QuickBooks
                                </span>
                              ) : (
                                <span className="balance-cleared-tag">✓ Settled</span>
                              )}
                            </div>
                          </td>
                          <td>
                            <Status value={account.status} />
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          /* Tab 2: Payment History View with Search and Filter */
          <div>
            {/* Payment Search & Filter Toolbar */}
            <div
              style={{
                padding: '10px 24px',
                borderBottom: '1px solid var(--line)',
                background: '#ffffff',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '12px',
              }}
            >
              {/* Payment Search Input */}
              <div style={{ position: 'relative', width: '320px' }}>
                <input
                  type="text"
                  placeholder="Search customer, reference, invoice #, date..."
                  value={paymentSearch}
                  onChange={(e) => setPaymentSearch(e.target.value)}
                  style={{
                    width: '100%',
                    padding: '6px 26px 6px 10px',
                    fontSize: '0.8rem',
                    border: '1px solid var(--line)',
                    borderRadius: '6px',
                    boxSizing: 'border-box',
                  }}
                />
                {paymentSearch && (
                  <button
                    type="button"
                    onClick={() => setPaymentSearch('')}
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

              {/* Source Filters */}
              <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                <button
                  type="button"
                  className="quiet-button"
                  style={{
                    padding: '4px 10px',
                    fontSize: '0.78rem',
                    fontWeight: paymentSourceFilter === 'all' ? 600 : 500,
                    background: paymentSourceFilter === 'all' ? '#0284c7' : '#ffffff',
                    color: paymentSourceFilter === 'all' ? '#ffffff' : 'var(--ink)',
                    borderColor: paymentSourceFilter === 'all' ? '#0284c7' : 'var(--line)',
                  }}
                  onClick={() => setPaymentSourceFilter('all')}
                >
                  All Sources ({payments.length})
                </button>
                <button
                  type="button"
                  className="quiet-button"
                  style={{
                    padding: '4px 10px',
                    fontSize: '0.78rem',
                    fontWeight: paymentSourceFilter === 'quickbooks' ? 600 : 500,
                    background: paymentSourceFilter === 'quickbooks' ? '#0284c7' : '#ffffff',
                    color: paymentSourceFilter === 'quickbooks' ? '#ffffff' : 'var(--ink)',
                    borderColor: paymentSourceFilter === 'quickbooks' ? '#0284c7' : 'var(--line)',
                  }}
                  onClick={() => setPaymentSourceFilter('quickbooks')}
                >
                  QuickBooks ({qboPaymentsCount})
                </button>
                <button
                  type="button"
                  className="quiet-button"
                  style={{
                    padding: '4px 10px',
                    fontSize: '0.78rem',
                    fontWeight: paymentSourceFilter === 'local' ? 600 : 500,
                    background: paymentSourceFilter === 'local' ? '#0284c7' : '#ffffff',
                    color: paymentSourceFilter === 'local' ? '#ffffff' : 'var(--ink)',
                    borderColor: paymentSourceFilter === 'local' ? '#0284c7' : 'var(--line)',
                  }}
                  onClick={() => setPaymentSourceFilter('local')}
                >
                  Historical / Local ({localPaymentsCount})
                </button>
              </div>
            </div>

            <div className="table-wrap">
              {filteredPayments.length === 0 ? (
                <div style={{ padding: '48px 24px', textAlign: 'center', color: 'var(--muted)' }}>
                  {paymentSearch || paymentSourceFilter !== 'all' ? (
                    <div>
                      <p style={{ margin: '0 0 10px 0' }}>
                        No payment records found matching the active search/filter.
                      </p>
                      <button
                        type="button"
                        className="quiet-button"
                        style={{ padding: '4px 10px', fontSize: '0.78rem' }}
                        onClick={() => {
                          setPaymentSearch('')
                          setPaymentSourceFilter('all')
                        }}
                      >
                        Clear filters
                      </button>
                    </div>
                  ) : (
                    <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: '8px' }}>
                      <span style={{ fontSize: '1.8rem', opacity: 0.8 }} role="img" aria-label="payments">🧾</span>
                      <strong style={{ color: 'var(--ink)' }}>
                        {isSales ? 'No Payment History Available' : 'No Payments Recorded'}
                      </strong>
                      <span style={{ fontSize: '0.85rem', maxWidth: '440px', lineHeight: 1.45 }}>
                        {isSales
                          ? 'No payment records found for your assigned customers. Confirmed customer payments and QuickBooks receipts will be listed here.'
                          : 'No payment records found. Payments synchronize automatically from connected QuickBooks company.'}
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Payment Ref</th>
                      <th>Customer</th>
                      <th>Related Invoices</th>
                      <th>Date</th>
                      <th>Amount</th>
                      <th>Source</th>
                      <th>Status</th>
                      {isAdmin && <th>Actions</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {filteredPayments.map((p) => {
                      const isQbo = p.source === 'QUICKBOOKS' || Boolean(p.qbo_payment_id)
                      const allocs = p.allocations || []
                      const isBusy = Boolean(syncingIds[p.qbo_payment_id])

                      return (
                        <tr key={p.id}>
                          <td>
                            <strong>{p.reference || p.id}</strong>
                            {p.qbo_payment_id && (
                              <span className="muted-code" style={{ display: 'block', marginTop: '3px' }}>
                                QBO #{p.qbo_payment_id}
                              </span>
                            )}
                          </td>
                          <td>
                            <strong>{p.customer || p.customer_id}</strong>
                            {p.account_id && (
                              <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>
                                {p.account_id}
                              </span>
                            )}
                          </td>
                          <td style={{ maxWidth: '240px' }}>
                            {allocs.length > 0 ? (
                              <div style={{ display: 'grid', gap: '3px' }}>
                                {allocs.map((alc) => (
                                  <span key={alc.id || alc.invoice_id} style={{ fontSize: '0.78rem' }}>
                                    <strong>{alc.invoice_number || alc.invoice_id}</strong>: USD {fmt(alc.allocated_amount)}
                                  </span>
                                ))}
                              </div>
                            ) : p.invoice_id ? (
                              <span style={{ fontSize: '0.78rem' }}>
                                Invoice {p.invoice_id}
                              </span>
                            ) : (
                              <span style={{ fontSize: '0.78rem', color: '#b45309', fontStyle: 'italic' }}>
                                Unapplied
                              </span>
                            )}
                          </td>
                          <td>
                            <span style={{ fontSize: '0.82rem' }}>{fmtDate(p.date)}</span>
                          </td>
                          <td>
                            <strong>USD {fmt(p.amount)}</strong>
                            {Number(p.unapplied_amount || 0) > 0 && (
                              <span style={{ display: 'block', fontSize: '0.72rem', color: '#b45309' }}>
                                Unapplied: USD {fmt(p.unapplied_amount)}
                              </span>
                            )}
                          </td>
                          <td>
                            <span
                              className={`source-badge ${isQbo ? 'quickbooks' : 'local'}`}
                            >
                              {isQbo ? '● QuickBooks' : '○ Historical / Local'}
                            </span>
                          </td>
                          <td>
                            <Status
                              value={
                                p.is_deleted
                                  ? 'Deleted'
                                  : p.is_voided
                                  ? 'Voided'
                                  : p.status || 'Cleared'
                              }
                            />
                          </td>
                          {isAdmin && (
                            <td>
                              {isQbo && p.qbo_payment_id ? (
                                <button
                                  type="button"
                                  className="quiet-button"
                                  style={{ padding: '4px 8px', fontSize: '0.75rem' }}
                                  disabled={isBusy || syncingAll}
                                  onClick={() => handleSyncSinglePayment(p.qbo_payment_id)}
                                >
                                  {isBusy ? 'Syncing...' : 'Re-sync'}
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
              )}
            </div>
          </div>
        )}
      </section>

      {/* Customer Statement Modal (NEW in Step 6.3) */}
      {selectedStatementAccount && (
        <CustomerStatementModal
          account={selectedStatementAccount}
          invoices={invoices}
          payments={payments}
          onClose={() => setSelectedStatementAccount(null)}
        />
      )}

      {/* QuickBooks Payment Modal (Existing untouched from Phase 5) */}
      {selectedAccountModal && (
        <PaymentModal
          account={selectedAccountModal}
          onClose={() => setSelectedAccountModal(null)}
        />
      )}

      {/* Batch Payment Sync Confirmation Modal (NEW in Step 6.4) */}
      <ConfirmBatchSyncModal
        isOpen={showConfirmPaymentSyncModal}
        title="Confirm Batch Payment Synchronization"
        category="QuickBooks Payments"
        description="This will query Intuit QuickBooks Online for newly cleared customer payments, payment allocations, credit adjustments, and voided transactions."
        impactDetails={[
          `${qboPaymentsCount} QuickBooks payment(s) previously synchronized; ${localPaymentsCount} historical/local payment(s) preserved.`,
          'Imports newly cleared client payments and updates invoice allocation records.',
          'Recalculates paid amounts and remaining balance due for commercial invoices.',
          'Updates customer account balances, credit limits, and settled statuses.',
          'Historical payments and local records are safely preserved without deletion.',
        ]}
        confirmLabel="Confirm & Sync Payments"
        isLoading={syncingAll}
        error={paymentSyncModalError}
        onConfirm={() => handleSyncAllPayments(false)}
        onCancel={() => {
          if (!syncingAll) {
            setPaymentSyncModalError('')
            setShowConfirmPaymentSyncModal(false)
          }
        }}
      />
    </div>
  )
}
