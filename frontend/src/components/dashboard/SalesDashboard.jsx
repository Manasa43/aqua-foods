/* eslint-disable react/prop-types */
import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { markNotificationReadApi } from '../../services/api'
import Status from '../common/Status'
import DashboardMetricCard from './DashboardMetricCard'
import {
  OrderStatusDonut,
  CustomerActivityList,
  ProductCatalogAvailability,
  StatusDistributionBar,
} from './DashboardCharts'
import { formatOrderStatusLabel, formatQuantity } from '../../utils/helpers'
import './dashboard.css'


export default function SalesDashboard({
  data = {},
  summary = {},
  onOrderClick,
  onNewOrder,
  onResubmitOrder,
  onNavigate,
}) {
  const { user } = useAuth()
  const [dismissedNotifIds, setDismissedNotifIds] = useState([])

  const allOrders = data.orders || []
  // Only actual orders created by this salesperson (or existing commercial orders) appear in workflow
  const orders = allOrders.filter((o) => !o.created_by || o.created_by === user?.id)
  const customers = data.customers || []
  const products = data.products || []
  const inventory = data.inventory || []
  const unreadNotifications = (data.notifications || []).filter(
    (n) => !n.is_read && !dismissedNotifIds.includes(n.id)
  )

  const handleDismissNotification = async (notifId) => {
    setDismissedNotifIds((prev) => [...prev, notifId])
    try {
      await markNotificationReadApi(notifId)
    } catch {
      // Keep dismissed locally in UI
    }
  }

  const pendingOrders = orders.filter(
    (o) => o.status === 'Pending' || o.status === 'Pending review'
  )
  const approvedOrders = orders.filter((o) => o.status === 'Approved')
  const rejectedOrders = orders.filter((o) => o.status === 'Rejected')

  return (
    <div className="dashboard-container">
      {/* Sales Hero Banner */}
      <div className="dashboard-hero sales-hero">
        <div className="hero-content">
          <div className="hero-role-badge sales">
            <span>💼</span> Commercial Sales Console
          </div>
          <h2 className="hero-title">
            Welcome back, {user?.name || 'Sales Representative'}
          </h2>
          <p className="hero-desc">
            Place client orders, monitor order approval progress with administration, verify cold-chain product stock, and manage buyer accounts.
          </p>
        </div>

        {/* Quick Actions */}
        <div className="hero-actions">
          <button
            type="button"
            className="hero-btn primary"
            onClick={onNewOrder}
          >
            <span>+</span> Create New Order
          </button>
          <button
            type="button"
            className="hero-btn secondary"
            onClick={() => onNavigate('/products')}
          >
            <span>🦐</span> Catalog & Pricing
          </button>
          <button
            type="button"
            className="hero-btn secondary"
            onClick={() => onNavigate('/customers')}
          >
            <span>👥</span> Customer Master
          </button>
        </div>
      </div>

      {/* Unread Approval & Rejection Notifications */}
      {unreadNotifications.length > 0 && (
        <section className="dash-card" style={{ borderLeft: '4px solid #0284c7', background: '#f8fafc', marginBottom: '20px' }}>
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title" style={{ color: '#0369a1' }}>
                Order Review Notifications
              </h3>
              <span className="dash-card-badge teal">
                {unreadNotifications.length} unread
              </span>
            </div>
          </div>
          <div className="dash-card-body" style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {unreadNotifications.map((notif) => (
              <div
                key={notif.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  background: '#ffffff',
                  border: '1px solid #cbd5e1',
                  borderRadius: '8px',
                  padding: '10px 14px',
                  gap: '12px',
                }}
              >
                <div>
                  <strong style={{ color: '#0f172a', fontSize: '0.88rem' }}>{notif.title}</strong>
                  <p style={{ margin: '4px 0 0', fontSize: '0.82rem', color: '#475569' }}>
                    {notif.message}
                  </p>
                </div>
                <button
                  type="button"
                  className="quiet-button"
                  style={{ padding: '6px 10px', fontSize: '0.78rem', whiteSpace: 'nowrap' }}
                  onClick={() => handleDismissNotification(notif.id)}
                >
                  Mark read
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Persistent Rejection Notifications Panel */}
      {rejectedOrders.length > 0 && (
        <section className="dash-card" style={{ borderLeft: '4px solid #ef4444', background: '#fffcfc', marginBottom: '24px' }}>
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title" style={{ color: '#b91c1c' }}>
                ⚠️ Rejected Orders Requiring Correction
              </h3>
              <span className="dash-card-badge" style={{ background: '#fee2e2', color: '#b91c1c' }}>
                {rejectedOrders.length} rejected by Admin
              </span>
            </div>
            <span style={{ fontSize: '0.78rem', color: '#b91c1c', fontWeight: 600 }}>
              Review reason, update details, and resubmit for approval
            </span>
          </div>
          <div className="dash-card-body" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {rejectedOrders.map((order) => (
              <div
                key={order.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  background: '#fef2f2',
                  border: '1px solid #fecaca',
                  borderRadius: '8px',
                  padding: '12px 16px',
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <strong style={{ color: '#991b1b', fontSize: '0.9rem' }}>{order.id}</strong>
                    <span style={{ fontSize: '0.8rem', color: '#475569' }}>
                      &bull; {order.customer} &bull; {order.product} ({formatQuantity(order.quantity)} {order.unit})
                    </span>
                  </div>
                  <p style={{ margin: '6px 0 0', fontSize: '0.84rem', color: '#7f1d1d' }}>
                    <strong>Rejection Reason:</strong> {order.rejection_reason || 'Administrative review rejection'}
                  </p>
                </div>
                <button
                  type="button"
                  className="primary-action"
                  style={{
                    padding: '8px 14px',
                    fontSize: '0.82rem',
                    background: '#dc2626',
                    borderColor: '#b91c1c',
                    whiteSpace: 'nowrap',
                  }}
                  onClick={() => {
                    if (onResubmitOrder) onResubmitOrder(order)
                    else onOrderClick(order)
                  }}
                >
                  Review & Fix Order &rarr;
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* KPI Cards Grid (5 Cards) */}
      <div className="dashboard-kpi-grid">
        <DashboardMetricCard
          label="Total Orders"
          value={orders.length}
          subtext={`USD ${Number(summary?.totalRevenue || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} volume`}
          icon="📋"
          variant="teal"
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Orders Created"
          value={orders.length}
          subtext="Commercial sales orders"
          icon="✍️"
          variant="default"
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Pending Approval"
          value={pendingOrders.length}
          subtext="In Admin review queue"
          icon="⏳"
          variant={pendingOrders.length > 0 ? 'warning' : 'default'}
          onClick={() => {
            const el = document.getElementById('sales-pending-orders')
            if (el) el.scrollIntoView({ behavior: 'smooth' })
            else onNavigate('/orders')
          }}
        />
        <DashboardMetricCard
          label="Approved Orders"
          value={approvedOrders.length}
          subtext="Authorized for fulfillment"
          icon="✅"
          variant="success"
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Rejected Orders"
          value={rejectedOrders.length}
          subtext={rejectedOrders.length > 0 ? "Requires correction & resubmit" : "No rejected orders"}
          icon="⚠️"
          variant={rejectedOrders.length > 0 ? "danger" : "default"}
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Total Customers"
          value={customers.length}
          subtext="Active client accounts"
          icon="🤝"
          variant="default"
          onClick={() => onNavigate('/customers')}
        />
      </div>

      {/* Analytics Row: Order Status Overview + Customer Activity */}
      <div className="dashboard-grid-2col">
        {/* Order Status Breakdown */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Order Status Overview</h3>
              <span className="dash-card-badge teal">{orders.length} orders</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/orders')}
            >
              Order List &rarr;
            </button>
          </div>
          <div className="dash-card-body">
            <OrderStatusDonut orders={orders} />
            <div style={{ marginTop: '20px', paddingTop: '16px', borderTop: '1px solid #edf2f7' }}>
              <span style={{ fontSize: '0.74rem', color: '#64748b', fontWeight: 700, textTransform: 'uppercase', display: 'block', marginBottom: '8px' }}>
                Pipeline Distribution
              </span>
              <StatusDistributionBar items={orders} />
            </div>
          </div>
        </section>

        {/* Customer Portfolio Activity */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Top Customer Accounts</h3>
              <span className="dash-card-badge blue">{customers.length} registered</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/customers')}
            >
              View Customers &rarr;
            </button>
          </div>
          <div className="dash-card-body">
            <CustomerActivityList customers={customers} orders={orders} />
          </div>
        </section>
      </div>

      {/* Product Catalog & Stock Availability Glance */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Product Catalog & Stock Availability</h3>
            <span className="dash-card-badge teal">Live Inventory</span>
          </div>
          <button
            type="button"
            className="dash-card-action"
            onClick={() => onNavigate('/products')}
          >
            Full Product Catalog &rarr;
          </button>
        </div>
        <div className="dash-card-body">
          <p style={{ fontSize: '0.82rem', color: '#64748b', margin: '0 0 16px 0' }}>
            Check real-time stock availability and export pricing before booking client orders.
          </p>
          <ProductCatalogAvailability products={products} inventory={inventory} />
        </div>
      </section>

      {/* Orders Awaiting Executive Approval (Read-Only Status, NO Approve/Reject buttons) */}
      <section className="dash-card" id="sales-pending-orders">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Orders Awaiting Approval</h3>
            <span className={`dash-card-badge ${pendingOrders.length > 0 ? 'amber' : 'teal'}`}>
              {pendingOrders.length} pending admin review
            </span>
          </div>
          <span style={{ fontSize: '0.75rem', color: '#b45309', fontWeight: 600 }}>
            🔒 Executive approval required before warehouse release
          </span>
        </div>

        {pendingOrders.length === 0 ? (
          <div className="dash-empty-state">
            <div className="dash-empty-icon">✅</div>
            <div className="dash-empty-title">No orders awaiting approval</div>
            <div className="dash-empty-desc">
              All commercial sales orders have been reviewed by management.
            </div>
          </div>
        ) : (
          <div className="dash-table-wrap">
            <table className="dash-table">
              <thead>
                <tr>
                  <th>Order Ref</th>
                  <th>Customer</th>
                  <th>Date</th>
                  <th>Product & Spec</th>
                  <th>Order Total</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {pendingOrders.map((order) => (
                  <tr
                    key={order.id}
                    className="clickable-row"
                    onClick={() => onOrderClick(order)}
                  >
                    <td>
                      <strong className="table-cell-title">{order.id}</strong>
                      <span className="table-cell-sub">Queue: Admin Review</span>
                    </td>
                    <td>
                      <strong className="table-cell-title">{order.customer}</strong>
                    </td>
                    <td>{order.date}</td>
                    <td>
                      <span className="table-cell-title">{order.product}</span>
                      <span className="table-cell-sub">
                        {formatQuantity(order.quantity)} {order.unit}
                      </span>
                    </td>
                    <td>
                      <strong className="table-cell-title">
                        USD {Number(order.total || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                      </strong>
                    </td>
                    <td>
                      <Status value={order.status} label={formatOrderStatusLabel(order.status)} />
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <button
                        type="button"
                        className="table-action-btn details"
                        onClick={(e) => {
                          e.stopPropagation()
                          onOrderClick(order)
                        }}
                      >
                        Inspect Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Recent Client Orders */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Recent Client Orders</h3>
            <span className="dash-card-badge">{orders.length} total</span>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <button
              type="button"
              className="hero-btn primary"
              style={{ padding: '6px 12px', fontSize: '0.78rem' }}
              onClick={onNewOrder}
            >
              + Place Order
            </button>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/orders')}
            >
              All Orders &rarr;
            </button>
          </div>
        </div>

        <div className="dash-table-wrap">
          <table className="dash-table">
            <thead>
              <tr>
                <th>Order Ref</th>
                <th>Customer</th>
                <th>Date</th>
                <th>Product</th>
                <th>Quantity</th>
                <th>Total Value</th>
                <th>Status</th>
                <th style={{ textAlign: 'right' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {orders.slice(0, 6).map((order) => (
                <tr
                  key={order.id}
                  className="clickable-row"
                  onClick={() => onOrderClick(order)}
                >
                  <td>
                    <strong className="table-cell-title">{order.id}</strong>
                    <span className="table-cell-sub">{order.date}</span>
                  </td>
                  <td>
                    <strong className="table-cell-title">{order.customer}</strong>
                  </td>
                  <td>{order.date}</td>
                  <td>{order.product}</td>
                  <td>
                    {formatQuantity(order.quantity)} {order.unit}
                  </td>
                  <td>
                    <strong className="table-cell-title">
                      USD {Number(order.total || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </strong>
                  </td>
                  <td>
                    <Status value={order.status} label={formatOrderStatusLabel(order.status)} />
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    {order.status === 'Rejected' && onResubmitOrder ? (
                      <button
                        type="button"
                        className="table-action-btn reject"
                        style={{ background: '#fef2f2', borderColor: '#fca5a5', color: '#b91c1c' }}
                        onClick={(e) => {
                          e.stopPropagation()
                          onResubmitOrder(order)
                        }}
                      >
                        Fix & Resubmit
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="table-action-btn details"
                        onClick={(e) => {
                          e.stopPropagation()
                          onOrderClick(order)
                        }}
                      >
                        View
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Sales Quick Action Shortcuts */}
      <section className="dash-card">
        <div className="dash-card-header">
          <h3 className="dash-card-title">Commercial Sales Shortcuts</h3>
          <span style={{ fontSize: '0.78rem', color: '#64748b' }}>Authorized Modules</span>
        </div>
        <div className="dash-card-body">
          <div className="quick-action-grid">
            <div className="quick-action-tile" onClick={onNewOrder}>
              <strong>✍️ Book Sales Order</strong>
              <span>Create new commercial order</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/orders')}>
              <strong>📋 Order Operations</strong>
              <span>Review order pipeline</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/customers')}>
              <strong>🤝 Customer Master</strong>
              <span>Manage buyer accounts</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/products')}>
              <strong>🦐 Product Catalog</strong>
              <span>Prices, specs, and packaging</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/inventory')}>
              <strong>📦 Check Stock Levels</strong>
              <span>Available cold-chain stock</span>
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}
