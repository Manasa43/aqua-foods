/* eslint-disable react/prop-types */
import { useCallback, useEffect, useState } from 'react'
import { fetchQboItemsApi } from '../../services/api'
import Modal from '../common/Modal'
import Status from '../common/Status'

export default function QboItemsModal({ onClose, onSelectItem }) {
  const [items, setItems] = useState([])
  const [realmId, setRealmId] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadItems = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const response = await fetchQboItemsApi(100, 1)
      setItems(Array.isArray(response?.items) ? response.items : [])
      setRealmId(response?.realm_id || '')
    } catch (err) {
      setError(err.message || 'Unable to load QuickBooks Sandbox items.')
      setItems([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadItems()
  }, [loadItems])

  return (
    <Modal title="QuickBooks Sandbox Items" onClose={onClose} className="qbo-customers-modal">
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
            {realmId ? `Connected Realm: ${realmId}` : 'QuickBooks Sandbox Item Catalog'}
          </span>
          <button
            type="button"
            className="quiet-button"
            disabled={loading}
            onClick={loadItems}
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
              Fetching active Items from QuickBooks Sandbox...
            </div>
          ) : items.length === 0 ? (
            <div style={{ padding: '32px', textAlign: 'center', color: 'var(--muted)' }}>
              No active QuickBooks items found.
            </div>
          ) : (
            <table style={{ minWidth: '580px' }}>
              <thead>
                <tr>
                  <th>Item Name</th>
                  <th>Type</th>
                  <th>Unit Price</th>
                  <th>Status</th>
                  <th>QBO Item ID</th>
                  {onSelectItem && <th>Select</th>}
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <strong>{item.name || '—'}</strong>
                      {item.sku && <span style={{ display: 'block', fontSize: '0.75rem', color: 'var(--muted)' }}>SKU: {item.sku}</span>}
                    </td>
                    <td>{item.type || '—'}</td>
                    <td>USD {Number(item.unit_price || 0).toFixed(2)}</td>
                    <td>
                      <Status value={item.active ? 'Active' : 'Inactive'} />
                    </td>
                    <td>
                      <span className="muted-code">#{item.id}</span>
                    </td>
                    {onSelectItem && (
                      <td>
                        <button
                          type="button"
                          className="quiet-button"
                          onClick={() => onSelectItem(item)}
                        >
                          Use Item
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </Modal>
  )
}

