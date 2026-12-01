/* eslint-disable react/prop-types */
import { useCallback, useEffect, useState } from 'react'
import { fetchQboCustomersApi } from '../../services/api'
import Modal from '../common/Modal'
import Status from '../common/Status'

const PAGE_LIMIT = 10

export default function QboCustomersModal({ onClose }) {
  const [customers, setCustomers] = useState([])
  const [realmId, setRealmId] = useState('')
  const [startPosition, setStartPosition] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadPage = useCallback(async (targetStart) => {
    setLoading(true)
    setError('')
    try {
      const response = await fetchQboCustomersApi(PAGE_LIMIT, targetStart)
      setCustomers(Array.isArray(response?.customers) ? response.customers : [])
      setRealmId(response?.realm_id || '')
      setStartPosition(targetStart)
    } catch (err) {
      setError(err.message || 'Unable to load QuickBooks customers.')
      setCustomers([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadPage(1)
  }, [loadPage])

  const formatBalance = (amount) =>
    Number(amount || 0).toLocaleString('en-US', {
      style: 'currency',
      currency: 'USD',
    })

  const canGoPrev = startPosition > 1 && !loading
  const canGoNext = customers.length === PAGE_LIMIT && !loading

  return (
    <Modal title="QuickBooks Sandbox Customers" onClose={onClose} className="qbo-customers-modal">
      <div style={{ display: 'grid', gap: '14px' }}>
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <span className="sync-label" style={{ marginLeft: 0 }}>
            {realmId ? `Connected Realm: ${realmId}` : 'Live QuickBooks Sandbox Directory'} &bull;{' '}
            Limit {PAGE_LIMIT} per page
          </span>
          <button
            type="button"
            className="quiet-button"
            disabled={loading}
            onClick={() => loadPage(startPosition)}
          >
            {loading ? 'Loading...' : 'Refresh'}
          </button>
        </div>

        {error && (
          <div className="alert" style={{ margin: 0 }}>
            {error}
          </div>
        )}

        <div className="table-wrap" style={{ maxHeight: '420px', overflowY: 'auto' }}>
          {loading ? (
            <div style={{ padding: '32px', textAlign: 'center', color: 'var(--muted)' }}>
              Fetching customers from QuickBooks Sandbox...
            </div>
          ) : customers.length === 0 ? (
            <div style={{ padding: '32px', textAlign: 'center', color: 'var(--muted)' }}>
              {error ? 'No QuickBooks customer data available.' : 'No customers found on this page.'}
            </div>
          ) : (
            <table style={{ minWidth: '640px' }}>
              <thead>
                <tr>
                  <th>Display Name</th>
                  <th>Contact</th>
                  <th>Balance</th>
                  <th>Status</th>
                  <th>QBO ID</th>
                </tr>
              </thead>
              <tbody>
                {customers.map((customer) => (
                  <tr key={customer.id}>
                    <td>
                      <strong>{customer.display_name || '—'}</strong>
                      {customer.company_name && <span>{customer.company_name}</span>}
                    </td>
                    <td>
                      <span>{customer.email || '—'}</span>
                      {customer.phone && <span>{customer.phone}</span>}
                    </td>
                    <td>{formatBalance(customer.balance)}</td>
                    <td>
                      <Status value={customer.active ? 'Active' : 'Inactive'} />
                    </td>
                    <td>
                      <span className="muted-code">#{customer.id}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            paddingTop: '8px',
            borderTop: '1px solid var(--line)',
          }}
        >
          <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>
            Showing positions {startPosition} – {startPosition + Math.max(customers.length - 1, 0)}
          </span>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              type="button"
              className="quiet-button"
              disabled={!canGoPrev}
              onClick={() => loadPage(Math.max(1, startPosition - PAGE_LIMIT))}
            >
              Previous
            </button>
            <button
              type="button"
              className="quiet-button"
              disabled={!canGoNext}
              onClick={() => loadPage(startPosition + PAGE_LIMIT)}
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

