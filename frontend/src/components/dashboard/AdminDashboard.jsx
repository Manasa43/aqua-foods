/* eslint-disable react/prop-types */
import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { syncPendingInvoicesToQboApi, syncQboPaymentsApi } from '../../services/api'
import Status from '../common/Status'
import Modal from '../common/Modal'
import ConfirmBatchSyncModal from '../common/ConfirmBatchSyncModal'
import DashboardMetricCard from './DashboardMetricCard'
import {
  OrderStatusDonut,
  WarehouseInventoryBar,
  ShipmentPipelineTracker,
  StatusDistributionBar,
} from './DashboardCharts'
import { formatQuantity } from '../../utils/helpers'
import './dashboard.css'

const fmtCurrency = (val) =>
  Number(val || 0).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })

export default function AdminDashboard({
  data = {},
  summary = {},
  onOrderClick,
  onReviewOrder,
  onNavigate,
  onRefresh,
}) {
  const { user } = useAuth()
  const [processingOrderId, setProcessingOrderId] = useState(null)
  const [actionError, setActionError] = useState('')
  const [rejectingOrder, setRejectingOrder] = useState(null)
  const [rejectionReason, setRejectionReason] = useState('')
  const [rejectError, setRejectError] = useState('')

  // Batch Sync confirmation states
  const [showInvoiceSyncModal, setShowInvoiceSyncModal] = useState(false)
  const [showPaymentSyncModal, setShowPaymentSyncModal] = useState(false)
  const [syncingInvoices, setSyncingInvoices] = useState(false)
  const [syncingPayments, setSyncingPayments] = useState(false)
  const [syncBanner, setSyncBanner] = useState(null)
  const [syncError, setSyncError] = useState('')

  const orders = data.orders || []
  const customers = data.customers || []
  const inventory = data.inventory || []
  const warehouses = data.warehouses || []
  const shipments = data.shipments || []
  const accounts = data.accounts || []
  const invoices = data.invoices || []
  const payments = data.payments || []

  // --------------------------------------------------------------------------
  // Financial & QuickBooks KPIs (Phase 6 Step 6.4)
  // --------------------------------------------------------------------------

  // 1. Outstanding Receivables: Sum of unpaid account balances (clamped >= 0 to avoid subtracting credit balances)
  const outstandingReceivables = accounts.length > 0
    ? accounts.reduce((sum, a) => sum + Math.max(0, Number(a.balance) || 0), 0)
    : invoices.reduce((sum, inv) => sum + Math.max(0, Number(inv.balance_due) || 0), 0)

  // 2. Total Invoiced: Gross total of all commercial invoices issued
  const totalInvoiced = invoices.length > 0
    ? invoices.reduce((sum, inv) => sum + (Number(inv.total_amount) || 0), 0)
    : accounts.reduce((sum, a) => sum + (Number(a.invoiced) || 0), 0)

  // 3. Total Collected: Confirmed payments received where status === 'Cleared', !is_voided, !is_deleted.
  // Never uses applied invoice totals (accounts.paid) as a fallback; shows unavailable state if authoritative records are missing.
  const hasAuthoritativePayments = Array.isArray(data.payments)
  const clearedPayments = hasAuthoritativePayments
    ? payments.filter(
        (p) =>
          String(p.status || '').toLowerCase() === 'cleared' &&
          !p.is_voided &&
          !p.is_deleted
      )
    : []
  const totalCollected = hasAuthoritativePayments
    ? clearedPayments.reduce((sum, p) => sum + (Number(p.amount) || 0), 0)
    : null

  // 4. Pending QuickBooks Sync Count: Invoices awaiting initial sync, retry outbox, or unsent email
  const pendingInvoices = invoices.filter(
    (inv) =>
      inv.qbo_sync_status === 'PENDING' ||
      inv.outbox_status === 'PENDING' ||
      inv.outbox_status === 'RETRYING'
  ).length
  const pendingEmails = invoices.filter(
    (inv) => inv.qbo_sync_status === 'SYNCED' && inv.qbo_email_status === 'NOT_SENT'
  ).length
  const pendingSyncCount = pendingInvoices + pendingEmails

  // 5. Failed QuickBooks Sync Count: Invoices or delivery outbox jobs flagged as failed
  const failedSyncCount = invoices.filter(
    (inv) =>
      inv.qbo_sync_status === 'FAILED' ||
      inv.outbox_status === 'FAILED' ||
      inv.qbo_email_status === 'FAILED'
  ).length

  // 6. Overall QuickBooks Synchronization Health
  const totalSyncTracked = invoices.length
  const fullySyncedCount = invoices.filter(
    (inv) => inv.qbo_sync_status === 'SYNCED' && inv.qbo_email_status === 'SENT'
  ).length
  const healthPercentage = totalSyncTracked > 0
    ? Math.round((fullySyncedCount / totalSyncTracked) * 100)
    : null

  let healthStatus = 'Optimal'
  let healthVariant = 'success'
  if (totalSyncTracked === 0) {
    healthStatus = 'No invoices to sync'
    healthVariant = 'default'
  } else if (failedSyncCount > 0) {
    healthStatus = `${failedSyncCount} Failing`
    healthVariant = 'alert'
  } else if (pendingSyncCount > 0) {
    healthStatus = `${pendingSyncCount} In Progress`
    healthVariant = 'warning'
  }

  // --------------------------------------------------------------------------
  // Batch QuickBooks Sync Handlers
  // --------------------------------------------------------------------------
  const handleConfirmBatchInvoices = async () => {
    if (syncingInvoices) return
    setSyncingInvoices(true)
    setSyncError('')
    setSyncBanner(null)
    try {
      const res = await syncPendingInvoicesToQboApi(25)
      const resData = res?.data || {}
      setSyncBanner({
        type: resData.failed > 0 || resData.retried > 0 ? 'warning' : 'success',
        text: `Batch Invoice Sync: Processed ${resData.processed || 0} job(s) (${resData.completed || 0} completed, ${resData.retried || 0} retried, ${resData.failed || 0} failed).`,
      })
      setShowInvoiceSyncModal(false)
      if (onRefresh) await onRefresh()
    } catch (err) {
      setSyncError(err.message || 'Failed to process batch invoice synchronization queue.')
    } finally {
      setSyncingInvoices(false)
    }
  }

  const handleConfirmBatchPayments = async () => {
    if (syncingPayments) return
    setSyncingPayments(true)
    setSyncError('')
    setSyncBanner(null)
    try {
      const res = await syncQboPaymentsApi(false)
      const resData = res?.data || {}
      setSyncBanner({
        type: resData.failed > 0 ? 'warning' : 'success',
        text: `QuickBooks Payment Sync: ${resData.synced || 0} newly imported, ${resData.already_synced || 0} verified, ${resData.updated || 0} updated, ${resData.voided || 0} voided${resData.failed > 0 ? `, ${resData.failed} failed` : ''}.`,
      })
      setShowPaymentSyncModal(false)
      if (onRefresh) await onRefresh()
    } catch (err) {
      setSyncError(err.message || 'Failed to synchronize QuickBooks payments.')
    } finally {
      setSyncingPayments(false)
    }
  }

  const pendingOrders = orders.filter(
    (o) => o.status === 'Pending' || o.status === 'Pending review'
  )
  const approvedOrders = orders.filter((o) => o.status === 'Approved')
  const activeShipments = shipments.filter(
    (s) => s.status !== 'Completed' && s.status !== 'Delivered'
  )

  const totalInventoryUnits = inventory.reduce(
    (sum, item) => sum + (Number(item.quantity) || 0),
    0
  )
  const totalReservedUnits = inventory.reduce(
    (sum, item) => sum + Math.max(0, Number(item.reserved) || 0),
    0
  )
  const totalAvailableUnits = Math.max(0, totalInventoryUnits - totalReservedUnits)

  const handleInlineDecision = async (e, orderId, decision) => {
    e.stopPropagation()
    setActionError('')
    setProcessingOrderId(orderId)
    try {
      if (onReviewOrder) {
        await onReviewOrder(orderId, decision)
      }
    } catch (err) {
      setActionError(err.message || `Failed to ${decision} order`)
    } finally {
      setProcessingOrderId(null)
    }
  }

  const handleOpenReject = (e, order) => {
    e.stopPropagation()
    setRejectingOrder(order)
    setRejectionReason('')
    setRejectError('')
  }

  const handleConfirmReject = async (e) => {
    e.preventDefault()
    if (!rejectionReason.trim()) {
      setRejectError('Please enter a rejection reason.')
      return
    }
    setActionError('')
    setProcessingOrderId(rejectingOrder.id)
    try {
      if (onReviewOrder) {
        await onReviewOrder(rejectingOrder.id, 'reject', rejectionReason.trim())
      }
      setRejectingOrder(null)
    } catch (err) {
      setRejectError(err.message || 'Failed to reject order')
    } finally {
      setProcessingOrderId(null)
    }
  }

  return (
    <div className="dashboard-container">
      {/* Admin Hero Banner */}
      <div className="dashboard-hero admin-hero">
        <div className="hero-content">
          <div className="hero-role-badge admin">
            <span>🛡️</span> Executive Administration Console
          </div>
          <h2 className="hero-title">
            Welcome back, {user?.name || 'Administrator'}
          </h2>
          <p className="hero-desc">
            You have full executive authority over commercial order approval, staff access controls, cold-chain inventory supervision, and carrier fulfillment.
          </p>
        </div>

        {/* Quick Action Buttons */}
        <div className="hero-actions">
          {pendingOrders.length > 0 && (
            <button
              type="button"
              className="hero-btn primary amber"
              onClick={() => {
                const el = document.getElementById('pending-approvals-table')
                if (el) el.scrollIntoView({ behavior: 'smooth' })
                else onNavigate('/orders')
              }}
            >
              <span>⏳</span> Review Pending ({pendingOrders.length})
            </button>
          )}
          <button
            type="button"
            className="hero-btn primary"
            onClick={() => onNavigate('/users')}
          >
            <span>👥</span> Manage Users
          </button>
          <button
            type="button"
            className="hero-btn secondary"
            onClick={() => onNavigate('/inventory')}
          >
            <span>📦</span> Stock & Depots
          </button>
        </div>
      </div>

      {actionError && (
        <div
          className="alert"
          role="alert"
          style={{
            margin: 0,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '12px',
          }}
        >
          <span>{actionError}</span>
          <button
            type="button"
            className="quiet-button"
            style={{ padding: '4px 10px', fontSize: '0.78rem' }}
            onClick={() => setActionError('')}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* KPI Cards Grid (6 Cards) */}
      <div className="dashboard-kpi-grid">
        <DashboardMetricCard
          label="Total Orders"
          value={orders.length}
          subtext={`USD ${Number(summary?.totalRevenue || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} portfolio`}
          icon="📋"
          variant="teal"
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Pending Approval"
          value={pendingOrders.length}
          subtext="Requires executive approval"
          icon="⏳"
          variant={pendingOrders.length > 0 ? 'warning' : 'default'}
          onClick={() => {
            const el = document.getElementById('pending-approvals-table')
            if (el) el.scrollIntoView({ behavior: 'smooth' })
            else onNavigate('/orders')
          }}
        />
        <DashboardMetricCard
          label="Approved Orders"
          value={approvedOrders.length}
          subtext="Released for fulfillment"
          icon="✅"
          variant="success"
          onClick={() => onNavigate('/orders')}
        />
        <DashboardMetricCard
          label="Total Inventory"
          value={`${totalInventoryUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg`}
          subtext={`${totalAvailableUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg available across depots`}
          icon="📦"
          variant="default"
          onClick={() => onNavigate('/inventory')}
        />
        <DashboardMetricCard
          label="Active Shipments"
          value={activeShipments.length}
          subtext={`${shipments.length} total consignments`}
          icon="🚚"
          variant={activeShipments.length > 0 ? 'teal' : 'default'}
          onClick={() => onNavigate('/shipments')}
        />
        <DashboardMetricCard
          label="Total Customers"
          value={customers.length}
          subtext="Verified commercial buyers"
          icon="👥"
          variant="default"
          onClick={() => onNavigate('/customers')}
        />
      </div>

      {/* Financial & QuickBooks Operations Executive Panel (Phase 6 Step 6.4) */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Financial &amp; QuickBooks Operations</h3>
            <span className={`dash-card-badge ${healthVariant}`}>
              {healthPercentage !== null
                ? `${healthStatus} \u2022 ${healthPercentage}% Health`
                : healthStatus}
            </span>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => {
                setSyncError('')
                setShowInvoiceSyncModal(true)
              }}
              title="Process pending invoice outbox jobs to QuickBooks"
            >
              ⚡ Process Invoices ({pendingInvoices})
            </button>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => {
                setSyncError('')
                setShowPaymentSyncModal(true)
              }}
              title="Synchronize cleared customer payments from QuickBooks"
            >
              🔄 Sync Payments
            </button>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/accounts')}
            >
              Ledger &amp; Accounts &rarr;
            </button>
          </div>
        </div>

        <div className="dash-card-body">
          {syncBanner && (
            <div
              style={{
                marginBottom: '16px',
                padding: '12px 16px',
                background: syncBanner.type === 'warning' ? '#fffbeb' : '#ecfdf5',
                border: `1px solid ${syncBanner.type === 'warning' ? '#fde68a' : '#a7f3d0'}`,
                color: syncBanner.type === 'warning' ? '#b45309' : '#065f46',
                borderRadius: '8px',
                fontSize: '0.85rem',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: '12px',
              }}
            >
              <span>{syncBanner.type === 'warning' ? '⚠' : '✓'} {syncBanner.text}</span>
              <button
                type="button"
                onClick={() => setSyncBanner(null)}
                style={{ background: 'none', border: 0, color: 'inherit', cursor: 'pointer', fontWeight: 'bold' }}
                aria-label="Dismiss message"
              >
                ✕
              </button>
            </div>
          )}

          {syncError && (
            <div className="alert" style={{ marginBottom: '16px', fontSize: '0.85rem' }}>
              {syncError}
            </div>
          )}

          <div className="dashboard-kpi-grid">
            {/* 1. Outstanding Receivables */}
            <DashboardMetricCard
              label="Outstanding Receivables"
              value={`USD ${fmtCurrency(outstandingReceivables)}`}
              subtext="Unpaid commercial balances due"
              icon="💰"
              variant={outstandingReceivables > 0 ? 'warning' : 'success'}
              onClick={() => onNavigate('/accounts')}
            />

            {/* 2. Total Invoiced */}
            <DashboardMetricCard
              label="Total Invoiced"
              value={`USD ${fmtCurrency(totalInvoiced)}`}
              subtext={`${invoices.length} commercial invoices generated`}
              icon="📄"
              variant="teal"
              onClick={() => onNavigate('/invoices')}
            />

            {/* 3. Total Collected */}
            <DashboardMetricCard
              label="Total Collected"
              value={hasAuthoritativePayments ? `USD ${fmtCurrency(totalCollected)}` : '—'}
              subtext={
                hasAuthoritativePayments
                  ? `${clearedPayments.length} cleared payment receipt(s)`
                  : 'Payment records unavailable'
              }
              icon="✅"
              variant={hasAuthoritativePayments ? 'success' : 'default'}
              onClick={() => onNavigate('/accounts')}
            />

            {/* 4. Pending QBO Sync */}
            <DashboardMetricCard
              label="Pending QBO Sync"
              value={pendingSyncCount}
              subtext={pendingInvoices > 0 ? `${pendingInvoices} invoices in outbox queue` : 'All invoices queued are processed'}
              icon="⏳"
              variant={pendingSyncCount > 0 ? 'warning' : 'default'}
              onClick={() => onNavigate('/invoices')}
            />

            {/* 5. Failed QBO Sync */}
            <DashboardMetricCard
              label="Failed QBO Sync"
              value={failedSyncCount}
              subtext={failedSyncCount > 0 ? 'Requires attention or retry' : 'Zero sync errors detected'}
              icon="⚠️"
              variant={failedSyncCount > 0 ? 'alert' : 'success'}
              onClick={() => onNavigate('/invoices')}
            />

            {/* 6. Overall QuickBooks Sync Health */}
            <DashboardMetricCard
              label="QBO Sync Health"
              value={healthPercentage !== null ? `${healthPercentage}%` : '—'}
              subtext={
                totalSyncTracked > 0
                  ? `${fullySyncedCount} of ${totalSyncTracked} invoices fully synced & emailed`
                  : 'No invoices to sync'
              }
              icon="🛡️"
              variant={healthVariant}
              onClick={() => onNavigate('/invoices')}
            />
          </div>
        </div>
      </section>

      {/* Analytics Row: Order Status Overview + Inventory Overview */}
      <div className="dashboard-grid-2col">
        {/* Order Status Overview */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Order Status Overview</h3>
              <span className="dash-card-badge teal">{orders.length} total</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/orders')}
            >
              View Orders &rarr;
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

        {/* Cold-Chain Inventory Overview */}
        <section className="dash-card">
          <div className="dash-card-header">
            <div className="dash-card-title-group">
              <h3 className="dash-card-title">Inventory & Depot Capacity</h3>
              <span className="dash-card-badge blue">{warehouses.length} depots</span>
            </div>
            <button
              type="button"
              className="dash-card-action"
              onClick={() => onNavigate('/warehouses')}
            >
              All Warehouses &rarr;
            </button>
          </div>
          <div className="dash-card-body">
            <WarehouseInventoryBar warehouses={warehouses} inventory={inventory} />
            <div
              style={{
                marginTop: '22px',
                padding: '14px 16px',
                borderRadius: '8px',
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontSize: '0.8rem',
              }}
            >
              <div>
                <span style={{ color: '#64748b', display: 'block' }}>Total Reserved Stock</span>
                <strong style={{ color: '#0f172a' }}>{totalReservedUnits.toLocaleString(undefined, { maximumFractionDigits: 1 })} kg</strong>
              </div>
              <div style={{ textAlign: 'right' }}>
                <span style={{ color: '#64748b', display: 'block' }}>Low Stock Alert Items</span>
                <strong style={{ color: summary.lowStockItems > 0 ? '#b91c1c' : '#059669' }}>
                  {summary.lowStockItems || 0} product lines
                </strong>
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* Shipment Status Overview */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Shipment Status Overview</h3>
            <span className="dash-card-badge teal">{activeShipments.length} in motion</span>
          </div>
          <button
            type="button"
            className="dash-card-action"
            onClick={() => onNavigate('/shipments')}
          >
            Live Tracking Console &rarr;
          </button>
        </div>
        <div className="dash-card-body">
          <ShipmentPipelineTracker shipments={shipments} />
        </div>
      </section>

      {/* Pending Orders Requiring Executive Approval */}
      <section className="dash-card" id="pending-approvals-table">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Pending Orders Requiring Approval</h3>
            <span className={`dash-card-badge ${pendingOrders.length > 0 ? 'amber' : 'teal'}`}>
              {pendingOrders.length} awaiting review
            </span>
          </div>
          <button
            type="button"
            className="dash-card-action"
            onClick={() => onNavigate('/orders')}
          >
            All Orders &rarr;
          </button>
        </div>

        {pendingOrders.length === 0 ? (
          <div className="dash-empty-state">
            <div className="dash-empty-icon">✅</div>
            <div className="dash-empty-title">All orders reviewed!</div>
            <div className="dash-empty-desc">
              There are currently no orders awaiting administrative approval.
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
                  <th>Warehouse Depot</th>
                  <th>Order Value</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Executive Action</th>
                </tr>
              </thead>
              <tbody>
                {pendingOrders.map((order) => {
                  const isBusy = processingOrderId === order.id
                  return (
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
                      <td>
                        <span className="table-cell-title">{order.product}</span>
                        <span className="table-cell-sub">
                          {formatQuantity(order.quantity)} {order.unit} &bull; {order.specification || 'Standard Spec'}
                        </span>
                      </td>
                      <td>
                        <span className="table-cell-title">{order.warehouse || 'Primary Depot'}</span>
                      </td>
                      <td>
                        <strong className="table-cell-title">
                          USD {Number(order.total || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                        </strong>
                        <span className="table-cell-sub">
                          USD {Number(order.price || 0).toFixed(2)} / {order.unit}
                        </span>
                      </td>
                      <td>
                        <Status
                          value={order.status}
                          label={order.status === 'Pending' ? 'Pending Approval' : order.status}
                        />
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '6px' }}>
                          <button
                            type="button"
                            className="table-action-btn approve"
                            disabled={isBusy}
                            onClick={(e) => handleInlineDecision(e, order.id, 'approve')}
                            title="Approve order for warehouse fulfillment"
                          >
                            {isBusy ? '...' : '✓ Approve'}
                          </button>
                          <button
                            type="button"
                            className="table-action-btn reject"
                            disabled={isBusy}
                            onClick={(e) => handleOpenReject(e, order)}
                            title="Reject and specify reason"
                          >
                            {isBusy ? '...' : '✕ Reject'}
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
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Recent Orders Across System */}
      <section className="dash-card">
        <div className="dash-card-header">
          <div className="dash-card-title-group">
            <h3 className="dash-card-title">Recent Commercial Orders</h3>
            <span className="dash-card-badge">{orders.length} total</span>
          </div>
          <button
            type="button"
            className="dash-card-action"
            onClick={() => onNavigate('/orders')}
          >
            View All ({orders.length}) &rarr;
          </button>
        </div>

        <div className="dash-table-wrap">
          <table className="dash-table">
            <thead>
              <tr>
                <th>Order Ref</th>
                <th>Customer</th>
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
                    <Status value={order.status} />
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
                      View
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Admin Quick Modules Directory */}
      <section className="dash-card">
        <div className="dash-card-header">
          <h3 className="dash-card-title">Executive Operations Shortcuts</h3>
          <span style={{ fontSize: '0.78rem', color: '#64748b' }}>Authorized Modules</span>
        </div>
        <div className="dash-card-body">
          <div className="quick-action-grid">
            <div className="quick-action-tile" onClick={() => onNavigate('/users')}>
              <strong>👥 User Management</strong>
              <span>Configure accounts and roles</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/products')}>
              <strong>🦐 Product Catalog</strong>
              <span>Specs, grades, and prices</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/inventory')}>
              <strong>📦 Stock & Inventory</strong>
              <span>Depot stocks & replenishment</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/warehouses')}>
              <strong>🏢 Warehouses</strong>
              <span>Locations and capacities</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/shipments')}>
              <strong>🚚 Consignments & Tracking</strong>
              <span>Carrier logistics and dispatch</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/customers')}>
              <strong>🤝 Customer Accounts</strong>
              <span>Buyer profiles and ports</span>
            </div>
            <div className="quick-action-tile" onClick={() => onNavigate('/accounts')}>
              <strong>💰 Accounts & Credit</strong>
              <span>Balances and payments</span>
            </div>
          </div>
        </div>
      </section>
      {rejectingOrder && (
        <Modal
          title={`Reject Order ${rejectingOrder.id}`}
          onClose={() => setRejectingOrder(null)}
        >
          <form onSubmit={handleConfirmReject}>
            <p style={{ margin: '0 0 14px', fontSize: '0.88rem', color: '#475569' }}>
              You are rejecting the order for <strong>{rejectingOrder.customer}</strong> ({rejectingOrder.product}, {formatQuantity(rejectingOrder.quantity)} {rejectingOrder.unit}).
            </p>

            <label htmlFor="rejectionReason" style={{ display: 'block', fontWeight: 600, fontSize: '0.85rem', marginBottom: '6px' }}>
              Rejection Reason <span style={{ color: '#b91c1c' }}>*</span>
            </label>
            <textarea
              id="rejectionReason"
              rows={4}
              value={rejectionReason}
              onChange={(e) => setRejectionReason(e.target.value)}
              placeholder="State the reason for rejection (e.g., unit price below threshold, insufficient depot margin, credit hold)..."
              required
              style={{
                width: '100%',
                padding: '10px 12px',
                borderRadius: '6px',
                border: '1px solid #cfd9d7',
                fontSize: '0.88rem',
                fontFamily: 'inherit',
                resize: 'vertical',
                boxSizing: 'border-box',
              }}
            />

            {rejectError && (
              <p className="form-error" style={{ marginTop: '10px' }}>
                {rejectError}
              </p>
            )}

            <div className="modal-actions" style={{ marginTop: '18px' }}>
              <button
                type="button"
                className="secondary-action"
                onClick={() => setRejectingOrder(null)}
                disabled={processingOrderId === rejectingOrder.id}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="primary-action"
                style={{ background: '#b91c1c', borderColor: '#991b1b' }}
                disabled={processingOrderId === rejectingOrder.id}
              >
                {processingOrderId === rejectingOrder.id ? 'Rejecting...' : 'Confirm Rejection'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Batch Invoice Sync Confirmation Modal (Phase 6 Step 6.4) */}
      <ConfirmBatchSyncModal
        isOpen={showInvoiceSyncModal}
        title="Confirm Batch Invoice Synchronization"
        category="QuickBooks Invoices"
        description="This will execute an outbox queue pass processing up to 25 pending commercial invoices through to Intuit QuickBooks Online Sandbox."
        impactDetails={[
          `${pendingInvoices} invoice(s) currently awaiting initial synchronization or outbox retry.`,
          'Generates official QBO DocNumbers and links line items to customer balances.',
          'Transmits customer notification emails upon successful QuickBooks sync.',
          'Automatically updates the Admin dashboard financial indicators upon completion.',
        ]}
        confirmLabel="Confirm & Process Queue"
        isLoading={syncingInvoices}
        error={syncError}
        onConfirm={handleConfirmBatchInvoices}
        onCancel={() => {
          if (!syncingInvoices) {
            setSyncError('')
            setShowInvoiceSyncModal(false)
          }
        }}
      />

      {/* Batch Payment Sync Confirmation Modal (Phase 6 Step 6.4) */}
      <ConfirmBatchSyncModal
        isOpen={showPaymentSyncModal}
        title="Confirm Batch Payment Synchronization"
        category="QuickBooks Payments"
        description="This will query Intuit QuickBooks Online for newly cleared customer payments, payment allocations, voids, and invoice status updates."
        impactDetails={[
          `${clearedPayments.length} cleared customer payment(s) currently on file.`,
          'Queries QuickBooks Online Sandbox for newly received customer payments.',
          'Applies payments to open invoices and recalculates outstanding balances.',
          'Preserves all historical and local payment records intact.',
          'Automatically refreshes Admin dashboard metrics upon completion.',
        ]}
        confirmLabel="Confirm & Sync Payments"
        isLoading={syncingPayments}
        error={syncError}
        onConfirm={handleConfirmBatchPayments}
        onCancel={() => {
          if (!syncingPayments) {
            setSyncError('')
            setShowPaymentSyncModal(false)
          }
        }}
      />
    </div>
  )
}
