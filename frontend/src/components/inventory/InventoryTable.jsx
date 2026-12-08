/* eslint-disable react/prop-types */
import {
  findProduct,
  findWarehouse,
  formatQuantity,
  getAvailableStock,
  isLowStock,
} from '../../utils/helpers'
import SectionHeader from '../common/SectionHeader'

export default function InventoryTable({
  inventory = [],
  products = [],
  warehouses = [],
}) {
  const lowCount = inventory.filter(isLowStock).length

  return (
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
              const available = Number.isFinite(Number(item.available))
                ? Number(item.available)
                : getAvailableStock(item)
              const reorderLevel = Number(item.reorder_level) || 0
              const isLow = item.status ? item.status === 'Low Stock' : isLowStock(item)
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
  )
}
