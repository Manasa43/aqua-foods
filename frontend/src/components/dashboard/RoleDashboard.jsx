/* eslint-disable react/prop-types */
import { useAuth } from '../../context/AuthContext'
import AdminDashboard from './AdminDashboard'
import SalesDashboard from './SalesDashboard'
import WarehouseDashboard from './WarehouseDashboard'

/**
 * Role-Based Dashboard Root Component
 * Dynamically selects and renders the dedicated dashboard matching
 * the database-backed role of the authenticated user.
 */
export default function RoleDashboard({
  summary,
  data,
  onOrderClick,
  onNewOrder,
  onResubmitOrder,
  onNewShipment,
  onEditShipment,
  onAdvanceShipment,
  onReviewOrder,
  onNavigate,
  onRefresh,
}) {
  const { role, isAdmin, isSales, isWarehouse } = useAuth()

  if (isAdmin) {
    return (
      <AdminDashboard
        summary={summary}
        data={data}
        onOrderClick={onOrderClick}
        onReviewOrder={onReviewOrder}
        onNavigate={onNavigate}
        onRefresh={onRefresh}
      />
    )
  }

  if (isSales) {
    return (
      <SalesDashboard
        summary={summary}
        data={data}
        onOrderClick={onOrderClick}
        onNewOrder={onNewOrder}
        onResubmitOrder={onResubmitOrder}
        onNavigate={onNavigate}
      />
    )
  }

  if (isWarehouse) {
    return (
      <WarehouseDashboard
        summary={summary}
        data={data}
        onOrderClick={onOrderClick}
        onNewShipment={onNewShipment}
        onEditShipment={onEditShipment}
        onAdvanceShipment={onAdvanceShipment}
        onNavigate={onNavigate}
      />
    )
  }

  // Fallback for unauthorized / unknown roles
  return (
    <div className="empty-state">
      <h3>Role Dashboard Unavailable</h3>
      <p>No operational workspace defined for role: {role || 'Guest'}.</p>
    </div>
  )
}
