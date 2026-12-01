/* eslint-disable react/prop-types */
import { normalizeShipmentStage } from '../../utils/shipments'

const STATUS_COLORS = {
  'Approved': '#10b981',
  'Pending review': '#f59e0b',
  'Pending': '#f59e0b',
  'Rejected': '#ef4444',
  'Ordered': '#f59e0b',
  'Packed': '#6366f1',
  'In Transit': '#0284c7',
  'In transit': '#0284c7',
  'Out for Delivery': '#0891b2',
  'Out for delivery': '#0891b2',
  'Delivered': '#0d9488',
  'Completed': '#0d9488',
  'Other': '#94a3b8',
}

/**
 * Modern SVG Donut Chart displaying Order Status Distribution
 */
export function OrderStatusDonut({ orders = [] }) {
  const total = orders.length

  const counts = orders.reduce((acc, order) => {
    const status = order.status || 'Pending review'
    acc[status] = (acc[status] || 0) + 1
    return acc
  }, {})

  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1])

  if (total === 0) {
    return (
      <div className="dash-empty-state">
        <div className="dash-empty-icon">📊</div>
        <div className="dash-empty-title">No orders recorded</div>
        <div className="dash-empty-desc">New orders will appear here in the status breakdown.</div>
      </div>
    )
  }

  // SVG circle calculations (radius 45, perimeter ~ 282.74)
  const radius = 45
  const circumference = 2 * Math.PI * radius
  let cumulativePercent = 0

  return (
    <div className="donut-layout">
      <div className="donut-svg-wrap">
        <svg viewBox="0 0 120 120" width="140" height="140" style={{ transform: 'rotate(-90deg)' }}>
          <circle
            cx="60"
            cy="60"
            r={radius}
            fill="none"
            stroke="#e2e8f0"
            strokeWidth="14"
          />
          {entries.map(([status, count]) => {
            const percent = count / total
            const strokeDasharray = `${percent * circumference} ${circumference}`
            const strokeDashoffset = -cumulativePercent * circumference
            cumulativePercent += percent
            const strokeColor = STATUS_COLORS[status] || STATUS_COLORS.Other

            return (
              <circle
                key={status}
                cx="60"
                cy="60"
                r={radius}
                fill="none"
                stroke={strokeColor}
                strokeWidth="14"
                strokeDasharray={strokeDasharray}
                strokeDashoffset={strokeDashoffset}
                strokeLinecap="round"
                style={{ transition: 'stroke-dasharray 0.5s ease' }}
              />
            )
          })}
        </svg>
        <div className="donut-center-text">
          <span className="donut-center-val">{total}</span>
          <span className="donut-center-lbl">Orders</span>
        </div>
      </div>

      <div className="donut-breakdown-list">
        {entries.map(([status, count]) => {
          const color = STATUS_COLORS[status] || STATUS_COLORS.Other
          const pct = Math.round((count / total) * 100)
          return (
            <div className="breakdown-row" key={status}>
              <div className="breakdown-row-left">
                <span className="legend-dot" style={{ backgroundColor: color }} />
                <span style={{ fontWeight: 600, color: '#1e293b' }}>{status}</span>
              </div>
              <div>
                <strong style={{ color: '#0f172a' }}>{count}</strong>{' '}
                <span style={{ fontSize: '0.74rem', color: '#64748b' }}>({pct}%)</span>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/**
 * Stacked horizontal distribution bar for quick percentage overviews
 */
export function StatusDistributionBar({ items = [], getStatus = (x) => x.status }) {
  const total = items.length
  if (total === 0) return null

  const counts = items.reduce((acc, item) => {
    const s = getStatus(item) || 'Other'
    acc[s] = (acc[s] || 0) + 1
    return acc
  }, {})

  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1])

  return (
    <div className="chart-box">
      <div className="status-bar-wrap">
        {entries.map(([status, count]) => {
          const widthPct = (count / total) * 100
          const bg = STATUS_COLORS[status] || STATUS_COLORS.Other
          return (
            <div
              key={status}
              className="status-bar-segment"
              style={{ width: `${widthPct}%`, backgroundColor: bg }}
              title={`${status}: ${count} (${Math.round(widthPct)}%)`}
            />
          )
        })}
      </div>
      <div className="status-bar-legend">
        {entries.map(([status, count]) => {
          const bg = STATUS_COLORS[status] || STATUS_COLORS.Other
          const pct = Math.round((count / total) * 100)
          return (
            <div className="legend-item" key={status}>
              <span className="legend-dot" style={{ backgroundColor: bg }} />
              <span>{status}:</span>
              <span className="legend-count">{count}</span>
              <span style={{ fontSize: '0.7rem', color: '#94a3b8' }}>({pct}%)</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/**
 * Breakdown of Stock Levels Across Warehouse Depots
 */
export function WarehouseInventoryBar({ warehouses = [], inventory = [] }) {
  if (warehouses.length === 0) {
    return <div className="dash-empty-desc">No warehouses configured in master data.</div>
  }

  // Calculate total stock per warehouse
  const dataByWh = warehouses.map((wh) => {
    const whStock = inventory.filter((inv) => inv.warehouse_id === wh.id)
    const totalQty = whStock.reduce((sum, i) => sum + (Number(i.quantity) || 0), 0)
    const reservedQty = whStock.reduce((sum, i) => sum + Math.max(0, Number(i.reserved) || 0), 0)
    const availableQty = Math.max(0, totalQty - reservedQty)
    return {
      ...wh,
      totalQty,
      reservedQty,
      availableQty,
      itemCount: whStock.length,
    }
  })

  const maxQty = Math.max(...dataByWh.map((d) => d.totalQty), 1)

  return (
    <div className="warehouse-meter-list">
      {dataByWh.map((wh) => {
        const fillPercent = Math.min(100, Math.round((wh.totalQty / maxQty) * 100))
        return (
          <div className="warehouse-meter-item" key={wh.id}>
            <div className="meter-header">
              <span className="meter-name">
                {wh.name}{' '}
                <span style={{ fontSize: '0.72rem', color: '#64748b', fontWeight: 400 }}>
                  ({wh.location || 'Depot'} &bull; Cap: {wh.capacity || 'N/A'})
                </span>
              </span>
              <span className="meter-val">
                <strong>{wh.totalQty.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg</strong>
              </span>
            </div>
            <div className="meter-track">
              <div className="meter-fill" style={{ width: `${Math.max(4, fillPercent)}%` }} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.72rem', color: '#64748b' }}>
              <span>Available: {wh.availableQty.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg</span>
              <span>Reserved: {wh.reservedQty.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg</span>
            </div>
          </div>
        )
      })}
    </div>
  )
}

/**
 * 5-Step Cold-Chain Shipment Lifecycle Tracker
 */
export function ShipmentPipelineTracker({ shipments = [] }) {
  const counts = {
    Ordered: 0,
    Packed: 0,
    'In Transit': 0,
    'Out for Delivery': 0,
    Delivered: 0,
  }
  shipments.forEach((s) => {
    const stage = normalizeShipmentStage(s.status)
    if (Object.prototype.hasOwnProperty.call(counts, stage)) {
      counts[stage] += 1
    }
  })

  const steps = [
    { title: 'Ordered', count: counts.Ordered, desc: 'Shipment created' },
    { title: 'Packed', count: counts.Packed, desc: 'Staged at warehouse' },
    { title: 'In Transit', count: counts['In Transit'], desc: 'Linehaul carrier en-route' },
    { title: 'Out for Delivery', count: counts['Out for Delivery'], desc: 'Destination dispatch' },
    { title: 'Delivered', count: counts.Delivered, desc: 'Consignee received' },
  ]

  return (
    <div className="shipment-pipeline">
      {steps.map((st) => {
        const isActive = st.count > 0
        return (
          <div className={`pipeline-step ${isActive ? 'active' : ''}`} key={st.title}>
            <div className="pipeline-step-head">
              <span className="pipeline-step-dot" />
              <span className="pipeline-step-count">{st.count}</span>
            </div>
            <span className="pipeline-step-title">{st.title}</span>
            <span style={{ fontSize: '0.7rem', color: '#64748b' }}>{st.desc}</span>
          </div>
        )
      })}
    </div>
  )
}

/**
 * Product Availability Breakdown for Sales and Warehouse
 */
export function ProductCatalogAvailability({ products = [], inventory = [] }) {
  if (products.length === 0) {
    return <div className="dash-empty-desc">No products available in catalog.</div>
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
      {products.slice(0, 5).map((prd) => {
        const stockItems = inventory.filter((inv) => inv.product_id === prd.id)
        const totalQty = stockItems.reduce((sum, item) => sum + (Number(item.quantity) || 0), 0)
        const reserved = stockItems.reduce((sum, item) => sum + Math.max(0, Number(item.reserved) || 0), 0)
        const available = Math.max(0, totalQty - reserved)
        const isLow = available <= 200

        return (
          <div
            key={prd.id}
            style={{
              padding: '10px 14px',
              borderRadius: '8px',
              background: '#f8fafc',
              border: '1px solid #e2e8f0',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            }}
          >
            <div>
              <strong style={{ fontSize: '0.84rem', color: '#0f172a' }}>{prd.name}</strong>
              <div style={{ fontSize: '0.72rem', color: '#64748b', marginTop: '2px' }}>
                Grade: {prd.grade || 'Standard'} &bull; Spec: {prd.specification || 'IQF'}
              </div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <strong style={{ fontSize: '0.88rem', color: isLow ? '#b91c1c' : '#047857' }}>
                {available.toLocaleString(undefined, { maximumFractionDigits: 1 })} {prd.unit || 'kg'} avail
              </strong>
              <div style={{ fontSize: '0.72rem', color: '#64748b', marginTop: '2px' }}>
                USD {Number(prd.price || 0).toFixed(2)} / {prd.unit || 'kg'}
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

/**
 * Top Customer Order Activity
 */
export function CustomerActivityList({ customers = [], orders = [] }) {
  if (customers.length === 0) {
    return <div className="dash-empty-desc">No registered customer accounts.</div>
  }

  // Calculate order volume and order counts per customer
  const customerStats = customers.map((c) => {
    const custOrders = orders.filter((o) => o.customer_id === c.id || o.customer === c.name)
    const orderCount = custOrders.length
    const totalSpend = custOrders.reduce((sum, o) => sum + (Number(o.total) || 0), 0)
    return {
      ...c,
      orderCount,
      totalSpend,
    }
  }).sort((a, b) => b.totalSpend - a.totalSpend)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
      {customerStats.slice(0, 5).map((cust) => (
        <div
          key={cust.id}
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: '10px 14px',
            borderRadius: '8px',
            background: '#f8fafc',
            border: '1px solid #e2e8f0',
          }}
        >
          <div>
            <strong style={{ fontSize: '0.84rem', color: '#0f172a' }}>{cust.name}</strong>
            <div style={{ fontSize: '0.72rem', color: '#64748b', marginTop: '2px' }}>
              {cust.destination_port || 'Domestic'} &bull; {cust.orderCount} order(s)
            </div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <strong style={{ fontSize: '0.88rem', color: '#0f172a' }}>
              USD {Number(cust.totalSpend || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </strong>
            <div style={{ fontSize: '0.72rem', color: '#0d9488' }}>
              Terms: {cust.payment_term || 'Net 30'}
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}
