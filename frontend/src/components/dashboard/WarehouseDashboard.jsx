/* eslint-disable react/prop-types */
import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import Status from '../common/Status'
import DashboardMetricCard from './DashboardMetricCard'
import {
  WarehouseInventoryBar,
  ShipmentPipelineTracker,
  ProductCatalogAvailability,
} from './DashboardCharts'
import { formatQuantity } from '../../utils/helpers'
import {
  getNextShipmentStage,
  isShipmentDelivered,
  normalizeShipmentStage,
} from '../../utils/shipments'
import './dashboard.css'


export default function WarehouseDashboard({
  data = {},
  onOrderClick,
  onNewShipment,
  onEditShipment,
  onAdvanceShipment,
  onNavigate,
}) {
  const { user } = useAuth()
  const [advancingId, setAdvancingId] = useState('')
  const [advanceError, setAdvanceError] = useState('')

  const orders = data.orders || []
  const inventory = data.inventory || []
  const warehouses = data.warehouses || []
  const shipments = data.shipments || []
  const products = data.products || []

  // Show only approved orders eligible for fulfillment (exclude Pending, Rejected, and already-created shipments)
  const approvedOrders = orders.filter((o) => {
    if (o.status !== 'Approved') return false
    const alreadyShipped = shipments.some((s) => s.order_id === o.id)
    return !alreadyShipped
  })
  const activeShipments = shipments.filter((s) => !isShipmentDelivered(s.status) && s.status !== 'Completed')
  const pendingDispatch = shipments.filter((s) =>
    ['Ordered', 'Packed'].includes(normalizeShipmentStage(s.status))
  )

  const handleQuickAdvance = async (shipment) => {
    if (!onAdvanceShipment) return
    setAdvanceError('')
    setAdvancingId(shipment.id)
    try {
      await onAdvanceShipment(shipment)
    } catch (err) {
      setAdvanceError(err.message || `Failed to advance shipment ${shipment.id}`)
    } finally {
      setAdvancingId('')
    }
  }

  const totalInventoryUnits = inventory.reduce(
    (sum, item) => sum + (Number(item.quantity) || 0),
    0
  )
  const totalReservedUnits = inventory.reduce(
    (sum, item) => sum + Math.max(0, Number(item.reserved) || 0),
    0
  )
  const totalAvailableUnits = Math.max(0, totalInventoryUnits - totalReservedUnits)

  return (
    <div className="dashboard-container">
      {/* Warehouse Hero Banner */}
      <div className="dashboard-hero warehouse-hero">
        <div className="hero-content">
          <div className="hero-role-badge warehouse">
            <span>📦</span> Cold-Chain Logistics & Fulfillment Console
          </div>
          <h2 className="hero-title">
            Welcome back, {user?.name || 'Warehouse Specialist'}
          </h2>
          <p className="hero-desc">
            Organize order picking, pack and temperature-check seafood containers, and dispatch carrier consignments.
          </p>
        </div>

        {/* Quick Actions */}
        <div className="hero-actions">
          <button
            type="button"
            className="hero-btn primary amber"
            onClick={() => onNewShipment && onNewShipment()}
          >
            <span>+</span> Create Shipment
          </button>
          <button
            type="button"
            className="hero-btn secondary"
            onClick={() => onNavigate('/inventory')}
          >
            <span>📦</span> Depots & Stock
          </button>
        </div>
      </div>

      {/* KPI Cards Grid (6 Cards) */}
      <div className="dashboard-kpi-grid">
        <DashboardMetricCard
          label="Warehouse Inventory"
          value={`${totalInventoryUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg`}
          subtext={`${inventory.length} active inventory lots`}
          icon="🏢"
          variant="teal"
          onClick={() => onNavigate('/inventory')}
        />
        <DashboardMetricCard
          label="Available Stock"
          value={`${totalAvailableUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg`}
          subtext="Unreserved and ready to allocate"
          icon="📦"
          variant="success"
          onClick={() => onNavigate('/inventory')}
        />
        <DashboardMetricCard
          label="Reserved Stock"
          value={`${totalReservedUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg`}
          subtext="Committed to booked orders"
          icon="🔒"
          variant="default"
          onClick={() => onNavigate('/inventory')}
        />
        <DashboardMetricCard
          label="Ready for Fulfillment"
          value={approvedOrders.length}
          subtext="Approved orders to pick/pack"
          icon="⏳"
          variant={approvedOrders.length > 0 ? 'warning' : 'default'}
          onClick={() => {
            const el = document.getElementById('approved-fulfillment-table')
            if (el) el.scrollIntoView({ behavior: 'smooth' })
            else onNavigate('/orders')
          }}
        />
        <DashboardMetricCard
          label="Active Shipments"
          value={activeShipments.length}
          subtext="In transit or scheduled"
          icon="🚚"
          variant={activeShipments.length > 0 ? 'teal' : 'default'}
          onClick={() => onNavigate('/shipments')}
        />
        <DashboardMetricCard
          label="Pending Dispatch"
          value={pendingDispatch.length}
          subtext="Packed awaiting carrier"
          icon="📦"
          variant={pendingDispatch.length > 0 ? 'warning' : 'default'}
          onClick={() => onNavigate('/shipments')}
        />
      </div>

      {/* Analytics Row: Inventory by Warehouse + Stock by Product */}
      <div className="dashboard-grid-2col">
        {/* Inventory by Warehouse Depots */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Inventory by Warehouse Facility</h3>
              <span className="dash-card-badge blue">{warehouses.length} depots</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/warehouses')}
            >
              Depot Details &rarr;
            </button>
          </div>
          <div className="dash-card-body">
            <WarehouseInventoryBar warehouses={warehouses} inventory={inventory} />
          </div>
        </section>

        {/* Stock by Product Line */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Product Stock & Allocation</h3>
              <span className="dash-card-badge teal">{products.length} products</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/inventory')}
            >
              Full Inventory Table &rarr;
            </button>
          </div>
          <div className="dash-card-body">
            <ProductCatalogAvailability products={products} inventory={inventory} />
          </div>
        </section>
      </div>

      {/* Shipment Status & Dispatch Pipeline */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Carrier Consignment Pipeline</h3>
            <span className="dash-card-badge teal">{shipments.length} consignments</span>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <button
              type="button"
              className="hero-btn primary amber"
              style={{ padding: '6px 12px', fontSize: '0.78rem' }}
              onClick={onNewShipment}
            >
              + Stage Consignment
            </button>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/shipments')}
            >
              Live Tracking &rarr;
            </button>
          </div>
        </div>
        <div className="dash-card-body">
          <ShipmentPipelineTracker shipments={shipments} />
        </div>
      </section>

      {/* Orders Ready for Picking & Packing (Approved Orders) */}
      <section className="dash-card" id="approved-fulfillment-table">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Orders Ready for Fulfillment</h3>
            <span className={`dash-card-badge ${approvedOrders.length > 0 ? 'teal' : 'default'}`}>
              {approvedOrders.length} approved by admin
            </span>
          </div>
          <span style={{ fontSize: '0.75rem', color: '#047857', fontWeight: 600 }}>
            Ready for pick/pack, temperature check, and container staging
          </span>
        </div>

        {approvedOrders.length === 0 ? (
          <div className="dash-empty-state">
            <div className="dash-empty-icon">📦</div>
            <div className="dash-empty-title">All approved orders staged</div>
            <div className="dash-empty-desc">
              There are no orders waiting for picking and packing at this moment.
            </div>
          </div>
        ) : (
          <div className="dash-table-wrap">
            <table className="dash-table">
              <thead>
                <tr>
                  <th>Order Ref</th>
                  <th>Customer</th>
                  <th>Product & Spec</th>
                  <th>Quantity & Weight</th>
                  <th>Origin Warehouse</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Fulfillment Action</th>
                </tr>
              </thead>
              <tbody>
                {approvedOrders.map((order) => (
                  <tr
                    key={order.id}
                    className="clickable-row"
                    onClick={() => onOrderClick(order)}
                  >
                    <td>
                      <strong className="table-cell-title">{order.id}</strong>
                      <span className="table-cell-sub">Date: {order.date}</span>
                    </td>
                    <td>
                      <strong className="table-cell-title">{order.customer}</strong>
                    </td>
                    <td>
                      <span className="table-cell-title">{order.product}</span>
                      <span className="table-cell-sub">{order.specification || 'Standard Spec'}</span>
                    </td>
                    <td>
                      <strong className="table-cell-title">
                        {formatQuantity(order.quantity)} {order.unit}
                      </strong>
                    </td>
                    <td>
                      <span className="table-cell-title">{order.warehouse || 'Primary Depot'}</span>
                    </td>
                    <td>
                      <Status value={order.status} />
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: '6px' }}>
                        <button
                          type="button"
                          className="table-action-btn stage"
                          onClick={(e) => {
                            e.stopPropagation()
                            if (onNewShipment) onNewShipment(order)
                            else onOrderClick(order)
                          }}
                          title="Create shipment for this approved order"
                        >
                          Create Shipment
                        </button>
                        <button
                          type="button"
                          className="table-action-btn details"
                          onClick={(e) => {
                            e.stopPropagation()
                            onOrderClick(order)
                          }}
                        >
                          Details
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Active Consignments & Dispatches */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Active Dispatches & Shipments</h3>
            <span className="dash-card-badge teal">{activeShipments.length} in motion</span>
          </div>
          <button
            type="button"
            className="dash-card-action"
            onClick={() => onNavigate('/shipments')}
          >
            All Shipments ({shipments.length}) &rarr;
          </button>
        </div>

        {advanceError && (
          <div className="form-error" style={{ margin: '0 20px 12px' }}>
            {advanceError}
          </div>
        )}

        {activeShipments.length === 0 ? (
          <div className="dash-empty-state">
            <div className="dash-empty-icon">🚚</div>
            <div className="dash-empty-title">No active consignments en route</div>
            <div className="dash-empty-desc">
              All previous carrier dispatches have completed delivery.
            </div>
          </div>
        ) : (
          <div className="dash-table-wrap">
            <table className="dash-table">
              <thead>
                <tr>
                  <th>Shipment ID</th>
                  <th>Order ID</th>
                  <th>Customer</th>
                  <th>Product</th>
                  <th>Quantity</th>
                  <th>Warehouse</th>
                  <th>Carrier</th>
                  <th>Tracking Number</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {activeShipments.map((shipment) => {
                  const linkedOrder = orders.find((o) => o.id === shipment.order_id)
                  const productText = shipment.product || linkedOrder?.product || 'Not assigned'
                  const quantityText = shipment.quantity
                    ? `${formatQuantity(shipment.quantity)} ${shipment.unit || linkedOrder?.unit || ''}`
                    : linkedOrder
                    ? `${formatQuantity(linkedOrder.quantity)} ${linkedOrder.unit || ''}`
                    : 'Not assigned'

                  return (
                    <tr key={shipment.id}>
                      <td>
                        <strong className="table-cell-title">{shipment.id}</strong>
                      </td>
                      <td>
                        <span className="table-cell-title">{shipment.order_id || 'Not assigned'}</span>
                      </td>
                      <td>{shipment.customer || linkedOrder?.customer || 'Not assigned'}</td>
                      <td>
                        <span className="table-cell-title">{productText}</span>
                      </td>
                      <td>
                        <strong className="table-cell-title">{quantityText}</strong>
                      </td>
                      <td>{shipment.warehouse || linkedOrder?.warehouse || 'Not assigned'}</td>
                      <td>
                        <span className="table-cell-title">{shipment.carrier || 'Not assigned'}</span>
                      </td>
                      <td>
                        <span style={{ fontFamily: 'monospace', fontSize: '0.78rem', color: shipment.tracking_number ? '#0284c7' : '#64748b' }}>
                          {shipment.tracking_number || 'Not assigned'}
                        </span>
                      </td>
                      <td>
                        <Status value={shipment.status || 'Not assigned'} />
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        {!isShipmentDelivered(shipment.status) && (
                          <div style={{ display: 'inline-flex', gap: '6px' }}>
                            {onAdvanceShipment && getNextShipmentStage(shipment.status) && (
                              <button
                                type="button"
                                className="table-action-btn stage"
                                disabled={advancingId === shipment.id}
                                onClick={() => handleQuickAdvance(shipment)}
                              >
                                {advancingId === shipment.id
                                  ? 'Advancing...'
                                  : `Advance \u2192 ${getNextShipmentStage(shipment.status)}`}
                              </button>
                            )}
                            <button
                              type="button"
                              className="table-action-btn details"
                              onClick={() => {
                                if (onEditShipment) onEditShipment(shipment)
                                else onNavigate('/shipments')
                              }}
                            >
                              Update
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>


      {/* Warehouse Logistics Shortcuts */}
      <section className="dash-card">
        <div className="dash-card-header">
          <h3 className="dash-card-title">Fulfillment & Logistics Shortcuts</h3>
          <span style={{ fontSize: '0.78rem', color: '#64748b' }}>Authorized Modules</span>
        </div>
        <div className="dash-card-body">
          <div className="quick-action-grid">
            <div className="quick-action-tile" onClick={() => onNewShipment && onNewShipment()}>
              <strong>📦 Create Carrier Shipment</strong>
              <span>Create Ordered shipment & dispatch</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/orders')}>
              <strong>📋 Orders for Fulfillment</strong>
              <span>View approved order queue</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/inventory')}>
              <strong>📦 Inventory Lots & Depots</strong>
              <span>Check cold store inventory</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/warehouses')}>
              <strong>🏢 Facility Details</strong>
              <span>Capacities and managers</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/shipments')}>
              <strong>🚚 Live Tracking Console</strong>
              <span>Follow consignments to delivery</span>
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}
