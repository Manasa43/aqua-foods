/* eslint-disable react/prop-types */
import { findProduct, formatQuantity, getAvailableStock } from '../../utils/helpers'

export default function WarehouseTable({ warehouses = [], inventory = [], products = [] }) {
  return (
    <div className="warehouse-grid">
      {warehouses.map((warehouse) => {
        // Use the actual relationship between warehouses and inventory records
        const warehouseItems = (inventory || []).filter(
          (item) => item.warehouse_id === warehouse.id
        )
        const totalStock = Number(
          warehouseItems.reduce((sum, item) => sum + (Number(item.quantity) || 0), 0).toFixed(2)
        )
        const unit = warehouseItems[0]?.unit || 'kg'

        return (
          <article className="warehouse-card" key={warehouse.id}>
            <div className="warehouse-top">
              <span className="warehouse-icon">W</span>
              <span className="muted-code">{warehouse.id}</span>
            </div>
            <h2>{warehouse.name}</h2>
            <p>{warehouse.location}</p>

            <div className="warehouse-meta">
              <span>
                <strong>
                  {formatQuantity(totalStock)} {unit}
                </strong>{' '}
                tracked stock
              </span>
              <span>
                <strong>{warehouse.capacity || 'Not assigned'}</strong> capacity
              </span>
            </div>

            {/* Products Stored Section */}
            <div className="warehouse-products-section">
              <div className="warehouse-products-header">
                <h4>Products Stored</h4>
                <span className="badge-count" style={{ fontSize: '0.75rem', fontWeight: 700, color: '#64748b' }}>
                  {warehouseItems.length} {warehouseItems.length === 1 ? 'product' : 'products'}
                </span>
              </div>

              {warehouseItems.length === 0 ? (
                <div className="warehouse-no-products">
                  No products currently recorded for this warehouse.
                </div>
              ) : (
                <div className="warehouse-products-list">
                  {warehouseItems.map((item) => {
                    const product = findProduct(products, item.product_id)
                    const onHand = Number(item.quantity) || 0
                    const reserved = Math.max(0, Number(item.reserved) || 0)
                    const available = getAvailableStock(item)
                    const itemUnit = item.unit || unit

                    const hasMetadata = Boolean(
                      item.lot_number || item.pallet_number || item.storage_location
                    )

                    return (
                      <div
                        className="warehouse-product-item"
                        key={item.id || `${warehouse.id}-${item.product_id}`}
                      >
                        <div className="warehouse-product-main">
                          <div className="warehouse-product-info">
                            <span className="product-name">
                              {product.name || item.product_id}
                            </span>
                            <span className="product-id-tag">{item.product_id}</span>
                          </div>
                          <div className="warehouse-product-quantities">
                            <span className="stock-available">
                              <strong>
                                {formatQuantity(available)} {itemUnit}
                              </strong>{' '}
                              available
                            </span>
                            <span className="stock-breakdown">
                              {formatQuantity(onHand)} on hand
                              {reserved > 0 ? `, ${formatQuantity(reserved)} reserved` : ''}
                            </span>
                          </div>
                        </div>

                        {hasMetadata && (
                          <div className="warehouse-product-meta">
                            {item.lot_number && (
                              <span className="meta-tag">Lot: {item.lot_number}</span>
                            )}
                            {item.pallet_number && (
                              <span className="meta-tag">Pallet: {item.pallet_number}</span>
                            )}
                            {item.storage_location && (
                              <span className="meta-tag">
                                Freezer/Location: {item.storage_location}
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>

            <div className="warehouse-foot">
              Manager: {warehouse.manager || 'Not assigned'}
            </div>
          </article>
        )
      })}
    </div>
  )
}
