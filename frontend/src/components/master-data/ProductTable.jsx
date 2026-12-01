/* eslint-disable react/prop-types */
import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import {
  getQboStatusApi,
  mapProductToQboItemApi,
  syncAllProductsToQboApi,
  syncSingleProductToQboApi,
} from '../../services/api'
import SectionHeader from '../common/SectionHeader'
import Status from '../common/Status'
import QboItemsModal from './QboItemsModal'

export default function ProductTable({ products, onPriceChange, onProductsSynced }) {
  const { isAdmin } = useAuth()
  const [qboStatus, setQboStatus] = useState({ loading: false, connected: false, realmId: null, error: '' })
  const [syncingAll, setSyncingAll] = useState(false)
  const [busyProductId, setBusyProductId] = useState('')
  const [mappingProduct, setMappingProduct] = useState(null)
  const [showQboItemsModal, setShowQboItemsModal] = useState(false)
  const [banner, setBanner] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')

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

  const handleSyncSingle = async (product) => {
    if (!isAdmin || syncingAll || busyProductId) return
    setBusyProductId(product.id)
    setErrorMessage('')
    setBanner(null)
    try {
      const res = await syncSingleProductToQboApi(product.id)
      const data = res?.data || {}
      setBanner({
        type: ['ambiguous', 'inactive_match'].includes(data.status) ? 'warning' : 'success',
        text: data.message || `${product.name} linked to QuickBooks Item #${data.qbo_item_id}.`,
      })
      if (onProductsSynced) await onProductsSynced()
    } catch (err) {
      setErrorMessage(err.message || `Failed to sync ${product.name} to QuickBooks.`)
    } finally {
      setBusyProductId('')
    }
  }

  const handleSyncAll = async () => {
    if (!isAdmin || syncingAll || busyProductId) return
    setSyncingAll(true)
    setErrorMessage('')
    setBanner(null)
    try {
      const res = await syncAllProductsToQboApi()
      const data = res?.data || {}
      setBanner({
        type: data.failed > 0 ? 'warning' : 'success',
        text: `Products synced: ${data.synced || 0} linked/created, ${data.already_synced || 0} verified, ${data.failed || 0} failed.`,
      })
      if (onProductsSynced) await onProductsSynced()
    } catch (err) {
      setErrorMessage(err.message || 'Failed to sync products with QuickBooks.')
    } finally {
      setSyncingAll(false)
    }
  }

  const handleSelectQboItem = async (qboItem) => {
    if (!mappingProduct) return
    const targetProduct = mappingProduct
    setMappingProduct(null)
    setShowQboItemsModal(false)
    setBusyProductId(targetProduct.id)
    setErrorMessage('')
    setBanner(null)
    try {
      await mapProductToQboItemApi(targetProduct.id, qboItem.id)
      setBanner({
        type: 'success',
        text: `${targetProduct.name} mapped to QuickBooks Item "${qboItem.name}" (#${qboItem.id}).`,
      })
      if (onProductsSynced) await onProductsSynced()
    } catch (err) {
      setErrorMessage(err.message || `Failed to map ${targetProduct.name} to QuickBooks Item.`)
    } finally {
      setBusyProductId('')
    }
  }

  return (
    <div style={{ display: 'grid', gap: '16px' }}>
      {isAdmin && banner && (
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
            aria-label="Dismiss notification"
          >
            ✕
          </button>
        </div>
      )}

      {isAdmin && errorMessage && (
        <div className="alert" style={{ margin: 0 }}>
          {errorMessage}
        </div>
      )}

      <section className="data-section">
        {isAdmin ? (
          <div className="section-toolbar">
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
              <div>
                <span className="record-count">{products.length} records</span>
                <span className="sync-label">Live operations data</span>
              </div>
              {qboStatus.loading ? (
                <Status value="Pending" />
              ) : qboStatus.connected ? (
                <Status value="Connected" />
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
                className="quiet-button"
                disabled={!qboStatus.connected || qboStatus.loading}
                onClick={() => {
                  setMappingProduct(null)
                  setShowQboItemsModal(true)
                }}
              >
                View QBO Items
              </button>
              <button
                type="button"
                className="primary-action"
                style={{ padding: '7px 14px', fontSize: '0.8rem' }}
                disabled={!qboStatus.connected || syncingAll || Boolean(busyProductId)}
                onClick={handleSyncAll}
              >
                {syncingAll ? 'Syncing Items...' : 'Sync Products to QuickBooks'}
              </button>
            </div>
          </div>
        ) : (
          <SectionHeader count={products.length} />
        )}

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Specification</th>
                <th>Current price</th>
                <th>Updated</th>
                {isAdmin && <th>QuickBooks Item</th>}
                {isAdmin && <th>QBO Mapping</th>}
              </tr>
            </thead>
            <tbody>
              {products.map((product) => {
                const isMapped = Boolean(product.qbo_item_id)
                const isBusy = syncingAll || busyProductId === product.id

                return (
                  <tr key={product.id}>
                    <td>
                      <strong>{product.name}</strong>
                      <span>
                        {product.category} / {product.id}
                      </span>
                    </td>
                    <td className="specification">{product.specification}</td>
                    <td>
                      <button
                        type="button"
                        className="price-button"
                        onClick={() => onPriceChange(product)}
                      >
                        <strong>
                          {product.currency} {Number(product.price || 0).toFixed(2)}
                        </strong>
                        <span>View price history</span>
                      </button>
                    </td>
                    <td>{product.updated}</td>
                    {isAdmin && (
                      <td>
                        {isMapped ? (
                          <div>
                            <Status value="Synced" />
                            <span className="muted-code" style={{ display: 'block', marginTop: '4px' }}>
                              Item #{product.qbo_item_id}
                            </span>
                          </div>
                        ) : (
                          <Status value="Not synced" />
                        )}
                      </td>
                    )}
                    {isAdmin && (
                      <td>
                        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className="quiet-button"
                            disabled={!qboStatus.connected || isBusy}
                            onClick={() => handleSyncSingle(product)}
                          >
                            {busyProductId === product.id ? 'Syncing...' : isMapped ? 'Verify' : 'Auto-Sync'}
                          </button>
                          <button
                            type="button"
                            className="quiet-button"
                            disabled={!qboStatus.connected || isBusy}
                            onClick={() => {
                              setMappingProduct(product)
                              setShowQboItemsModal(true)
                            }}
                          >
                            Map Item
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      {isAdmin && showQboItemsModal && (
        <QboItemsModal
          onClose={() => {
            setShowQboItemsModal(false)
            setMappingProduct(null)
          }}
          onSelectItem={mappingProduct ? handleSelectQboItem : undefined}
        />
      )}
    </div>
  )
}
