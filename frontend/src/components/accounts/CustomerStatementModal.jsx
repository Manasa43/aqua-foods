/* eslint-disable react/prop-types */
import { useMemo, useState } from 'react'
import Modal from '../common/Modal'
import Status from '../common/Status'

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

export default function CustomerStatementModal({
  account,
  invoices = [],
  payments = [],
  onClose,
}) {
  const [typeFilter, setTypeFilter] = useState('ALL') // 'ALL' | 'INVOICES' | 'PAYMENTS'

  // Build unified chronological ledger
  const { ledger, totalDebits, totalCredits } = useMemo(() => {
    if (!account) return { ledger: [], totalDebits: 0, totalCredits: 0 }

    // 1. Gather relevant customer invoices
    const custInvoices = invoices.filter(
      (inv) =>
        (account.customer_id && inv.customer_id === account.customer_id) ||
        (account.id && inv.account_id === account.id) ||
        (account.customer && inv.customer === account.customer)
    )

    // 2. Gather relevant customer payments
    const custPayments = payments.filter(
      (p) =>
        !p.is_voided &&
        !p.is_deleted &&
        ((account.customer_id && p.customer_id === account.customer_id) ||
          (account.id && p.account_id === account.id) ||
          (account.customer && p.customer === account.customer) ||
          p.allocations?.some((alc) =>
            custInvoices.some((inv) => inv.id === alc.invoice_id)
          ))
    )

    // 3. Map to standard transaction shape
    const rawItems = []

    custInvoices.forEach((inv) => {
      rawItems.push({
        id: `INV-${inv.id}`,
        type: 'INVOICE',
        date: inv.issued_at || inv.created_at || inv.date || '',
        reference: inv.invoice_number || inv.id,
        description: inv.order_id ? `Commercial Invoice for Order #${inv.order_id}` : 'Commercial Invoice',
        debit: Number(inv.total_amount || 0),
        credit: 0,
        status: inv.status || 'OPEN',
        raw: inv,
      })
    })

    custPayments.forEach((p) => {
      const isQbo = p.source === 'QUICKBOOKS' || Boolean(p.qbo_payment_id)
      const allocText =
        p.allocations && p.allocations.length > 0
          ? `Applied to ${p.allocations.map((a) => a.invoice_number || a.invoice_id).join(', ')}`
          : p.reference || (isQbo ? 'QuickBooks Payment' : 'Customer Payment')

      rawItems.push({
        id: `PAY-${p.id}`,
        type: 'PAYMENT',
        date: p.date || p.synced_at || '',
        reference: p.reference || p.id,
        qboPaymentId: p.qbo_payment_id,
        description: allocText,
        debit: 0,
        credit: Number(p.amount || 0),
        status: p.status || 'Cleared',
        raw: p,
      })
    })

    // 4. Sort chronologically (earliest to latest)
    const parseTime = (val) => {
      if (!val) return 0
      const t = new Date(val).getTime()
      return Number.isNaN(t) ? 0 : t
    }

    rawItems.sort((a, b) => {
      const timeDiff = parseTime(a.date) - parseTime(b.date)
      if (timeDiff !== 0) return timeDiff
      // Invoices come before payments on same timestamp
      if (a.type === 'INVOICE' && b.type === 'PAYMENT') return -1
      if (a.type === 'PAYMENT' && b.type === 'INVOICE') return 1
      return 0
    })

    // 5. Calculate running balance
    let running = 0
    let debits = 0
    let credits = 0

    const computed = rawItems.map((item) => {
      debits += item.debit
      credits += item.credit
      running = running + item.debit - item.credit
      return {
        ...item,
        runningBalance: running,
      }
    })

    return {
      ledger: computed,
      totalDebits: debits,
      totalCredits: credits,
    }
  }, [account, invoices, payments])

  const filteredLedger = useMemo(() => {
    if (typeFilter === 'INVOICES') return ledger.filter((item) => item.type === 'INVOICE')
    if (typeFilter === 'PAYMENTS') return ledger.filter((item) => item.type === 'PAYMENT')
    return ledger
  }, [ledger, typeFilter])

  const balance = Number(account?.balance || 0)
  const isSettled = balance <= 0
  const creditLimit = Number(account?.credit_limit || 0)
  const availableCredit = Math.max(0, creditLimit - balance)

  return (
    <Modal
      title={`Financial Statement: ${account?.customer || 'Customer'}`}
      className="customer-statement-modal"
      onClose={onClose}
    >
      <div style={{ display: 'grid', gap: '16px', padding: '16px 4px 8px' }}>
        {/* Customer Header & Summary Cards */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <h3 style={{ margin: 0, fontSize: '1.25rem', color: '#0f172a' }}>
                {account?.customer}
              </h3>
              <span className="account-code-tag">{account?.id}</span>
            </div>
            {account?.customer_id && (
              <span style={{ fontSize: '0.78rem', color: 'var(--muted)', display: 'block', marginTop: '2px' }}>
                Customer Code: {account.customer_id}
              </span>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span
              className={`status ${isSettled ? 'paid' : 'unpaid'}`}
              style={{ padding: '6px 14px', fontSize: '0.85rem', fontWeight: 600 }}
            >
              <span></span>
              {isSettled ? '✓ Zero Balance (Settled)' : `Outstanding: USD ${fmt(balance)}`}
            </span>
          </div>
        </div>

        {/* Financial KPI Grid */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))',
            gap: '10px',
            background: '#f8fafc',
            border: '1px solid var(--line)',
            borderRadius: '10px',
            padding: '14px 18px',
          }}
        >
          <div>
            <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>Total Invoiced</span>
            <strong style={{ fontSize: '1rem', color: '#0f172a' }}>USD {fmt(account?.invoiced || totalDebits)}</strong>
          </div>
          <div>
            <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>Confirmed Paid</span>
            <strong style={{ fontSize: '1rem', color: '#059669' }}>USD {fmt(account?.paid || totalCredits)}</strong>
          </div>
          <div>
            <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>Balance Due</span>
            <strong style={{ fontSize: '1.05rem', color: isSettled ? '#059669' : '#b45309' }}>
              USD {fmt(balance)}
            </strong>
          </div>
          <div>
            <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>Credit Limit</span>
            <strong style={{ fontSize: '1rem', color: '#0f172a' }}>USD {fmt(creditLimit)}</strong>
          </div>
          <div>
            <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>Available Credit</span>
            <strong style={{ fontSize: '1rem', color: '#0284c7' }}>USD {fmt(availableCredit)}</strong>
          </div>
        </div>

        {/* Filter Toolbar */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '8px',
            marginTop: '4px',
          }}
        >
          <div style={{ display: 'flex', gap: '6px' }}>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '4px 10px',
                fontSize: '0.78rem',
                fontWeight: typeFilter === 'ALL' ? 600 : 500,
                background: typeFilter === 'ALL' ? '#0284c7' : '#ffffff',
                color: typeFilter === 'ALL' ? '#ffffff' : 'var(--ink)',
                borderColor: typeFilter === 'ALL' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setTypeFilter('ALL')}
            >
              All Transactions ({ledger.length})
            </button>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '4px 10px',
                fontSize: '0.78rem',
                fontWeight: typeFilter === 'INVOICES' ? 600 : 500,
                background: typeFilter === 'INVOICES' ? '#0284c7' : '#ffffff',
                color: typeFilter === 'INVOICES' ? '#ffffff' : 'var(--ink)',
                borderColor: typeFilter === 'INVOICES' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setTypeFilter('INVOICES')}
            >
              Invoices ({ledger.filter((i) => i.type === 'INVOICE').length})
            </button>
            <button
              type="button"
              className="quiet-button"
              style={{
                padding: '4px 10px',
                fontSize: '0.78rem',
                fontWeight: typeFilter === 'PAYMENTS' ? 600 : 500,
                background: typeFilter === 'PAYMENTS' ? '#0284c7' : '#ffffff',
                color: typeFilter === 'PAYMENTS' ? '#ffffff' : 'var(--ink)',
                borderColor: typeFilter === 'PAYMENTS' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setTypeFilter('PAYMENTS')}
            >
              Payments ({ledger.filter((i) => i.type === 'PAYMENT').length})
            </button>
          </div>

          <span style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
            Chronological Statement &bull; Running Balance
          </span>
        </div>

        {/* Ledger Table */}
        {filteredLedger.length === 0 ? (
          <div
            className="empty-state"
            style={{
              padding: '36px 20px',
              textAlign: 'center',
              border: '1px dashed var(--line)',
              borderRadius: '8px',
              background: '#fafcfb',
            }}
          >
            <span style={{ fontSize: '2rem', display: 'block', marginBottom: '8px' }}>📋</span>
            <strong style={{ color: 'var(--ink)', display: 'block' }}>No Transactions Recorded</strong>
            <p style={{ color: 'var(--muted)', fontSize: '0.85rem', maxWidth: '380px', margin: '6px auto 0', lineHeight: 1.4 }}>
              {typeFilter === 'ALL'
                ? 'No invoice charges or payment records were found for this customer account.'
                : `No ${typeFilter.toLowerCase()} found for this account.`}
            </p>
          </div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: '360px', overflowY: 'auto' }}>
            <table style={{ width: '100%', fontSize: '0.82rem' }}>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Type</th>
                  <th>Reference</th>
                  <th>Details</th>
                  <th style={{ textAlign: 'right' }}>Charges (+)</th>
                  <th style={{ textAlign: 'right' }}>Payments (-)</th>
                  <th style={{ textAlign: 'right' }}>Running Balance</th>
                </tr>
              </thead>
              <tbody>
                {filteredLedger.map((item) => {
                  const isInv = item.type === 'INVOICE'

                  return (
                    <tr key={item.id}>
                      <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(item.date)}</td>
                      <td>
                        <span
                          style={{
                            display: 'inline-block',
                            fontSize: '0.7rem',
                            fontWeight: 700,
                            padding: '2px 6px',
                            borderRadius: '4px',
                            background: isInv ? '#eff6ff' : '#ecfdf5',
                            color: isInv ? '#1d4ed8' : '#047857',
                            border: `1px solid ${isInv ? '#bfdbfe' : '#a7f3d0'}`,
                          }}
                        >
                          {isInv ? 'INVOICE' : 'PAYMENT'}
                        </span>
                      </td>
                      <td>
                        <strong>{item.reference}</strong>
                        {item.qboPaymentId && (
                          <span className="muted-code" style={{ display: 'block', fontSize: '0.7rem' }}>
                            QBO #{item.qboPaymentId}
                          </span>
                        )}
                      </td>
                      <td style={{ maxWidth: '200px' }}>
                        <span style={{ fontSize: '0.78rem', color: 'var(--ink)' }}>{item.description}</span>
                        {item.status && (
                          <span style={{ display: 'block', marginTop: '2px' }}>
                            <Status value={item.status} />
                          </span>
                        )}
                      </td>
                      <td style={{ textAlign: 'right', color: isInv ? '#0f172a' : 'var(--muted)', fontWeight: isInv ? 600 : 400 }}>
                        {item.debit > 0 ? `USD ${fmt(item.debit)}` : '—'}
                      </td>
                      <td style={{ textAlign: 'right', color: !isInv ? '#059669' : 'var(--muted)', fontWeight: !isInv ? 600 : 400 }}>
                        {item.credit > 0 ? `USD ${fmt(item.credit)}` : '—'}
                      </td>
                      <td
                        style={{
                          textAlign: 'right',
                          fontWeight: 700,
                          color: item.runningBalance > 0 ? '#b45309' : '#059669',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        USD {fmt(item.runningBalance)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Modal Actions */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '10px' }}>
          <span style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
            Payments synchronize automatically with QuickBooks Online.
          </span>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              type="button"
              className="quiet-button"
              onClick={() => window.print()}
              title="Print Customer Statement"
            >
              Print Statement
            </button>
            <button type="button" className="primary-action" onClick={onClose}>
              Close
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

