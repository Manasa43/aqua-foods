/* eslint-disable react/prop-types */
import { useCallback, useEffect, useState } from 'react'
import { fetchInventoryMovementsApi } from '../../services/api'
import {
  findProduct,
  findWarehouse,
  formatMovementType,
  formatQuantity,
  getAvailableStock,
  isLowStock,
  isReservationMovement,
} from '../../utils/helpers'
import SectionHeader from '../common/SectionHeader'

export default function InventoryTable({
  inventory = [],
  products = [],
  warehouses = [],
}) {
  const lowCount = inventory.filter(isLowStock).length
  const [movements, setMovements] = useState([])
  const [movementsLoading, setMovementsLoading] = useState(true)
  const [movementsError, setMovementsError] = useState('')

  const loadMovements = useCallback(async () => {
    setMovementsLoading(true)
    setMovementsError('')
    try {
      const response = await fetchInventoryMovementsApi()
      setMovements(response?.movements || [])
    } catch (err) {
      setMovementsError(err.message || 'Unable to load stock transaction history.')
    } finally {
      setMovementsLoading(false)
    }
  }, [])

  useEffect(() => {
    loadMovements()
  }, [loadMovements, inventory])

  return (
    <div style={{ display: 'grid', gap: '20px' }}>
      <section className="data-section">
        <SectionHeader
          count={inventory.length}
          alert={lowCount ? `${lowCount} low-stock alerts` : 'All stock levels healthy'}
        />

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Warehouse</th>
                <th>On hand</th>
                <th>Reserved</th>
                <th>Available</th>
                <th>Reorder level</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {inventory.map((item) => {
                const onHand = Number(item.quantity) || 0
                const reserved = Math.max(0, Number(item.reserved) || 0)
                const available = getAvailableStock(item)
                const reorderLevel = Number(item.reorder_level) || 0
                const isLow = isLowStock(item) || onHand < reorderLevel
                const product = findProduct(products, item.product_id)
                const warehouse = findWarehouse(warehouses, item.warehouse_id)

                return (
                  <tr key={item.id} className={isLow ? 'low-row' : ''}>
                    <td>
                      <div className="product-title-row">
                        <strong>{product.name}</strong>
                        {isLow && (
                          <span
                            className="order-more-warning-badge"
                            role="status"
                            data-testid="order-more-warning"
                            title={`Stock quantity (${formatQuantity(onHand)} ${item.unit}) / available (${formatQuantity(available)} ${item.unit}) is below reorder level (${formatQuantity(reorderLevel)} ${item.unit})`}
                          >
                            ⚠ Order More
                          </span>
                        )}
                      </div>
                      <span>{item.product_id}</span>
                    </td>
                    <td>{warehouse.name}</td>
                    <td>
                      {formatQuantity(onHand)} {item.unit}
                    </td>
                    <td>
                      {formatQuantity(reserved)} {item.unit}
                    </td>
                    <td>
                      <strong>
                        {formatQuantity(available)} {item.unit}
                      </strong>
                    </td>
                    <td>
                      {formatQuantity(reorderLevel)} {item.unit}
                    </td>
                    <td>
                      {isLow ? (
                        <span
                          className="status reorder-required"
                          title={`Available stock (${formatQuantity(available)} ${item.unit}) is at or below reorder threshold (${formatQuantity(reorderLevel)} ${item.unit})`}
                        >
                          <span></span>Low Stock
                        </span>
                      ) : (
                        <span
                          className="status completed"
                          title={`Stock level is healthy (${formatQuantity(available)} ${item.unit})`}
                        >
                          <span></span>In Stock
                        </span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="data-section" aria-label="Stock Transaction History">
        <div
          className="section-toolbar"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '14px 24px',
            borderBottom: '1px solid var(--line)',
            background: '#fafcfb',
          }}
        >
          <div>
            <strong>Stock Transaction History</strong>
            <span style={{ marginLeft: '10px', fontSize: '0.8rem', color: 'var(--muted)' }}>
              {movements.length} recorded stock transactions
            </span>
          </div>
          <button
            type="button"
            className="quiet-button"
            style={{ padding: '6px 12px', fontSize: '0.78rem' }}
            onClick={loadMovements}
            disabled={movementsLoading}
          >
            {movementsLoading ? 'Refreshing...' : 'Refresh History'}
          </button>
        </div>

        {movementsError && (
          <div className="alert" style={{ margin: '12px 24px 0' }}>
            {movementsError}
          </div>
        )}

        <div className="table-wrap">
          {movementsLoading && movements.length === 0 ? (
            <div style={{ padding: '28px', textAlign: 'center', color: 'var(--muted)' }}>
              Loading stock transaction history...
            </div>
          ) : movements.length === 0 ? (
            <div style={{ padding: '28px', textAlign: 'center', color: 'var(--muted)' }}>
              No stock deductions or restorations recorded yet.
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Transaction Type</th>
                  <th>Order ID</th>
                  <th>Product</th>
                  <th>Warehouse</th>
                  <th>Quantity Change</th>
                  <th>Stock Balance</th>
                </tr>
              </thead>
              <tbody>
                {movements.map((mov) => {
                  const product = findProduct(products, mov.product_id)
                  const warehouse = findWarehouse(warehouses, mov.warehouse_id)
                  const matchingInv = inventory.find(
                    (i) => i.id === mov.inventory_id || (i.warehouse_id === mov.warehouse_id && i.product_id === mov.product_id)
                  )
                  const unit = matchingInv?.unit || product?.unit || 'kg'
                  const delta = Number(mov.quantity_delta || 0)
                  const isReserveEvt = isReservationMovement(mov.movement_type)
                  const dateText = mov.created_at
                    ? new Date(mov.created_at).toLocaleString()
                    : '—'

                  return (
                    <tr key={mov.id}>
                      <td>
                        <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>{dateText}</span>
                      </td>
                      <td>
                        <strong>{formatMovementType(mov.movement_type)}</strong>
                      </td>
                      <td>
                        <span className="muted-code">{mov.order_id || '—'}</span>
                      </td>
                      <td>
                        <strong>{product?.name || mov.product_id}</strong>
                        <span>{mov.product_id}</span>
                      </td>
                      <td>{warehouse?.name || mov.warehouse_id}</td>
                      <td>
                        <strong style={{ color: isReserveEvt ? '#0284c7' : delta < 0 ? '#b91c1c' : '#047857' }}>
                          {delta > 0 ? `+${formatQuantity(delta)}` : formatQuantity(delta)} {unit}
                        </strong>
                      </td>
                      <td>
                        <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
                          {isReserveEvt ? 'Reserved: ' : 'On Hand: '}
                          {formatQuantity(mov.quantity_before)} &rarr;{' '}
                          <strong style={{ color: 'var(--ink)' }}>
                            {formatQuantity(mov.quantity_after)} {unit}
                          </strong>
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  )
}
