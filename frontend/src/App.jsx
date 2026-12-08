/* eslint-disable react/prop-types */
import { useEffect, useRef, useState } from 'react'
import {
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from 'react-router-dom'
import './App.css'
import './components/auth/Auth.css'
import ForgotPasswordPage from './components/auth/ForgotPasswordPage'
import LoginPage from './components/auth/LoginPage'
import ProtectedRoute from './components/auth/ProtectedRoute'
import ResetPasswordPage from './components/auth/ResetPasswordPage'
import UnauthorizedPage from './components/auth/UnauthorizedPage'
import Chatbot from './components/chatbot/Chatbot'
import RoleDashboard from './components/dashboard/RoleDashboard'
import PriceModal from './components/master-data/PriceModal'
import ModuleView from './components/ModuleView'
import OrderDeleteModal from './components/orders/OrderDeleteModal'
import OrderDetails from './components/orders/OrderDetails'
import OrderForm from './components/orders/OrderForm'
import OrderResubmitModal from './components/orders/OrderResubmitModal'
import ShipmentModal from './components/shipments/ShipmentModal'
import WelcomePage from './components/welcome/WelcomePage'
import { useAuth } from './context/AuthContext'
import {
  advanceShipmentApi,
  apiRequest,
  createShipmentApi,
  deleteOrderApi,
  loadMasterData,
  reviewOrderApi,
  updateShipmentApi,
} from './services/api'
import { isLowStock } from './utils/helpers'

const allModules = [

  {
    id: 'orders',
    path: '/orders',
    label: 'Order Operations',
    note: 'Review and place orders',
    icon: 'O',
    group: 'Operations',
    roles: ['ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'],
  },
  {
    id: 'inventory',
    path: '/inventory',
    label: 'Inventory',
    note: 'Stock and alerts',
    icon: 'I',
    group: 'Operations',
    roles: ['ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'],
  },
  {
    id: 'warehouses',
    path: '/warehouses',
    label: 'Warehouses',
    note: 'Locations and capacity',
    icon: 'W',
    group: 'Operations',
    roles: ['ADMIN', 'WAREHOUSE_PERSON'],
  },
  {
    id: 'shipments',
    path: '/shipments',
    label: 'Shipments',
    note: 'Live order tracking',
    icon: 'S',
    group: 'Operations',
    roles: ['ADMIN', 'WAREHOUSE_PERSON'],
  },
  {
    id: 'accounts',
    path: '/accounts',
    label: 'Accounts & Credit',
    note: 'Balances and payments',
    icon: '$',
    group: 'Finance',
    roles: ['ADMIN', 'SALES_PERSON'],
  },
  {
    id: 'invoices',
    path: '/invoices',
    label: 'Invoices & QBO Sync',
    note: 'Local invoices & QuickBooks',
    icon: 'F',
    group: 'Finance',
    roles: ['ADMIN', 'SALES_PERSON'],
  },
  {
    id: 'customers',
    path: '/customers',
    label: 'Customer Master',
    note: 'Buyer accounts',
    icon: 'C',
    group: 'Master data',
    roles: ['ADMIN', 'SALES_PERSON'],
  },
  {
    id: 'products',
    path: '/products',
    label: 'Product Master',
    note: 'Specifications and pricing',
    icon: 'P',
    group: 'Master data',
    roles: ['ADMIN', 'SALES_PERSON'],
  },
  {
    id: 'users',
    path: '/users',
    label: 'User Management',
    note: 'Manage staff and roles',
    icon: 'U',
    group: 'Administration',
    roles: ['ADMIN'],
  },
]

const dashboardModule = {
  id: 'dashboard',
  path: '/dashboard',
  label: 'Dashboard',
  note: 'Overview and cashflow',
  icon: 'A',
  group: 'Operations',
  roles: ['ADMIN', 'SALES_PERSON', 'WAREHOUSE_PERSON'],
}

function ModuleIcon({ id, fallback }) {
  const p = {
    width: 15,
    height: 15,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 2.2,
    strokeLinecap: 'round',
    strokeLinejoin: 'round',
    'aria-hidden': 'true',
  }
  switch (id) {
    case 'dashboard':
      return (
        <svg {...p}>
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
        </svg>
      )
    case 'orders':
      return (
        <svg {...p}>
          <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" />
          <rect x="8" y="2" width="8" height="4" rx="1" ry="1" />
          <path d="M9 12h6M9 16h4" />
        </svg>
      )
    case 'inventory':
      return (
        <svg {...p}>
          <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
          <polyline points="3.27 6.96 12 12.01 20.73 6.96" />
          <line x1="12" y1="22.08" x2="12" y2="12" />
        </svg>
      )
    case 'warehouses':
      return (
        <svg {...p}>
          <path d="M3 21h18M3 7l9-4 9 4v14H3V7z" />
          <path d="M9 21v-7h6v7" />
        </svg>
      )
    case 'shipments':
      return (
        <svg {...p}>
          <rect x="1" y="3" width="15" height="13" rx="1" />
          <polygon points="16 8 20 8 23 11 23 16 16 16 16 8" />
          <circle cx="5.5" cy="18.5" r="2.5" />
          <circle cx="18.5" cy="18.5" r="2.5" />
        </svg>
      )
    case 'accounts':
      return (
        <svg {...p}>
          <rect x="2" y="5" width="20" height="14" rx="2" />
          <line x1="2" y1="10" x2="22" y2="10" />
        </svg>
      )
    case 'invoices':
      return (
        <svg {...p}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <line x1="8" y1="13" x2="16" y2="13" />
          <line x1="8" y1="17" x2="13" y2="17" />
        </svg>
      )
    case 'customers':
      return (
        <svg {...p}>
          <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
          <circle cx="9" cy="7" r="4" />
          <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />
        </svg>
      )
    case 'products':
      return (
        <svg {...p}>
          <path d="M12 2a10 10 0 0 0-4 1" />
          <path d="M2 12c3-2 6-2 9 0s6 2 9 0" />
          <path d="M2 17c3-2 6-2 9 0s6 2 9 0" />
          <circle cx="17" cy="7" r="3" />
        </svg>
      )
    case 'users':
      return (
        <svg {...p}>
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          <path d="M9 12l2 2 4-4" />
        </svg>
      )
    default:
      return <span>{fallback || '•'}</span>
  }
}

const emptyData = {
  customers: [],
  products: [],
  orders: [],
  warehouses: [],
  inventory: [],
  shipments: [],
  accounts: [],
  invoices: [],
  payments: [],
  attachments: [],
  notifications: [],
}

function OperationsConsole() {
  const { user, logout, role, isAdmin, isSales, isWarehouse, isAuthenticated } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()

  const [data, setData] = useState(emptyData)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedOrder, setSelectedOrder] = useState(null)
  const [selectedProduct, setSelectedProduct] = useState(null)
  const [priceHistory, setPriceHistory] = useState([])
  const [showOrderForm, setShowOrderForm] = useState(false)
  const [resubmittingOrder, setResubmittingOrder] = useState(null)
  const [deletingOrder, setDeletingOrder] = useState(null)
  const [editingShipment, setEditingShipment] = useState(null)
  const [showNewShipmentModal, setShowNewShipmentModal] = useState(false)
  const [initialShipmentOrderId, setInitialShipmentOrderId] = useState('')
  const contentRef = useRef(null)

  // Map route path to module ID
  const pathname = location.pathname.toLowerCase()
  let activeModule = 'dashboard'

  if (pathname.startsWith('/order')) {
    activeModule = 'orders'
  } else if (pathname.startsWith('/inventory')) {
    activeModule = 'inventory'
  } else if (pathname.startsWith('/warehouse')) {
    activeModule = 'warehouses'
  } else if (pathname.startsWith('/shipment')) {
    activeModule = 'shipments'
  } else if (pathname.startsWith('/account')) {
    activeModule = 'accounts'
  } else if (pathname.startsWith('/invoice')) {
    activeModule = 'invoices'
  } else if (pathname.startsWith('/customer')) {
    activeModule = 'customers'
  } else if (pathname.startsWith('/product')) {
    activeModule = 'products'
  } else if (pathname.startsWith('/admin/users') || pathname.startsWith('/user')) {
    activeModule = 'users'
  } else if (pathname.startsWith('/admin')) {
    activeModule = 'dashboard'
  }

  // Check authorization for current module
  const currentModuleDef =
    activeModule === 'dashboard'
      ? dashboardModule
      : allModules.find((m) => m.id === activeModule)

  const isAuthorizedForCurrentModule =
    !currentModuleDef || currentModuleDef.roles.includes(role)

  const loadData = () =>
    loadMasterData()
      .then(setData)
      .catch((loadError) => setError(loadError.message))
      .finally(() => setLoading(false))

  useEffect(() => {
    loadData()
  }, [])

  // Refresh live data when switching into operational stock/order/shipment tabs
  useEffect(() => {
    if (activeModule === 'inventory' || activeModule === 'orders' || activeModule === 'shipments') {
      loadData()
    }
    if (activeModule !== 'shipments') return undefined
    const timer = setInterval(loadData, 30000)
    return () => clearInterval(timer)
  }, [activeModule])

  // Handle URL deep links like /orders/new or /orders/:id
  useEffect(() => {
    if (pathname === '/orders/new' && (isAdmin || isSales)) {
      setShowOrderForm(true)
    }
  }, [pathname, isAdmin, isSales])

  // Reset main content scroll when navigating to another route
  useEffect(() => {
    if (contentRef.current) {
      contentRef.current.scrollTop = 0
    }
  }, [pathname])

  const updateOrder = (order) => {
    setData((current) => ({
      ...current,
      orders: current.orders.map((item) => (item.id === order.id ? order : item)),
    }))
    setSelectedOrder(order)
  }

  const reviewOrder = async (firstArg, secondArg, thirdArg) => {
    let targetId, decision, reason
    if (thirdArg !== undefined) {
      targetId = firstArg
      decision = secondArg
      reason = thirdArg
    } else if (secondArg !== undefined) {
      if (firstArg === 'approve' || firstArg === 'reject') {
        targetId = selectedOrder?.id
        decision = firstArg
        reason = secondArg
      } else {
        targetId = firstArg
        decision = secondArg
      }
    } else {
      targetId = selectedOrder?.id
      decision = firstArg
    }
    if (!targetId) return
    const updated = await reviewOrderApi(targetId, decision, reason)
    updateOrder(updated)
    await loadData()
    return updated
  }

  const handleDeleteOrder = async (orderId, reason) => {
    const result = await deleteOrderApi(orderId, reason)
    if (result?.deleted) {
      setData((current) => ({
        ...current,
        orders: current.orders.filter((item) => item.id !== orderId),
      }))
      if (selectedOrder?.id === orderId) {
        setSelectedOrder(null)
      }
    } else if (result?.id) {
      updateOrder(result)
    }
    setDeletingOrder(null)
    await loadData()
    return result
  }

  const openPriceHistory = (product) => {
    setSelectedProduct(product)
    apiRequest(`/api/products/${product.id}/price-history`)
      .then((result) => setPriceHistory(result.history || []))
      .catch(() => setPriceHistory([]))
  }

  const saveProductPrice = (product) => {
    setData((current) => ({
      ...current,
      products: current.products.map((item) => (item.id === product.id ? product : item)),
    }))
    setSelectedProduct(null)
  }

  const handleSaveShipment = async (payload) => {
    if (payload.id) {
      await updateShipmentApi(payload.id, payload)
    } else {
      await createShipmentApi(payload)
    }
    await loadData()
    setEditingShipment(null)
    setShowNewShipmentModal(false)
    setInitialShipmentOrderId('')
  }

  const handleOpenNewShipment = (order = null) => {
    setEditingShipment(null)
    setInitialShipmentOrderId(order?.id || '')
    setShowNewShipmentModal(true)
  }

  const handleAdvanceShipment = async (shipment) => {
    await advanceShipmentApi(shipment.id)
    await loadData()
  }

  const handleStageFromOrder = (order) => {
    setSelectedOrder(null)
    handleOpenNewShipment(order)
  }

  // Filter modules visible to user role
  const allowedModules = allModules.filter((item) => item.roles.includes(role))

  const activeInfo =
    activeModule === 'dashboard'
      ? dashboardModule
      : allModules.find((item) => item.id === activeModule)

  const summary = {
    totalRevenue: data.orders.reduce((sum, order) => sum + (Number(order.total) || 0), 0),
    openBalance: data.accounts.reduce((sum, account) => sum + (Number(account.balance) || 0), 0),
    lowStockItems: data.inventory.filter(isLowStock).length,
    activeShipments: data.shipments.filter(
      (shipment) => shipment.status !== 'Delivered' && shipment.status !== 'Completed'
    ).length,
  }

  // Show only approved orders that are eligible for fulfillment (exclude pending, rejected, and already staged)
  const approvedOrders = data.orders.filter(
    (o) => o.status === 'Approved' && !data.shipments.some((s) => s.order_id === o.id)
  )

  return (
    <div className="app-shell">
      <aside className="sidebar" id="app-sidebar" aria-label="Operations Navigation">
        <button
          type="button"
          className="brand-button"
          onClick={() => navigate('/dashboard')}
        >
          <div className="brand">
            <div className="brand-mark">A</div>
            <div>
              <strong>AquaFoods</strong>
              <span>Operations console</span>
            </div>
          </div>
        </button>

        {/* Dashboard Link */}
        <nav className="module-nav" style={{ marginBottom: '14px' }}>
          <button
            type="button"
            className={activeModule === 'dashboard' ? 'module-link active' : 'module-link'}
            onClick={() => navigate('/dashboard')}
          >
            <span className="module-icon">
              <ModuleIcon id="dashboard" fallback="D" />
            </span>
            <span>
              <strong>Dashboard</strong>
              <small>Overview and cashflow</small>
            </span>
          </button>
        </nav>

        {/* Role-Specific Modules */}
        {['Operations', 'Finance', 'Master data', 'Administration'].map((group) => {
          const groupModules = allowedModules.filter((item) => item.group === group)
          if (groupModules.length === 0) return null

          return (
            <div key={group}>
              <div className="sidebar-label">{group}</div>
              <nav className="module-nav" aria-label={`${group} modules`}>
                {groupModules.map((module) => (
                  <button
                    type="button"
                    key={module.id}
                    className={activeModule === module.id ? 'module-link active' : 'module-link'}
                    onClick={() => navigate(module.path)}
                  >
                    <span className="module-icon">
                      <ModuleIcon id={module.id} fallback={module.icon} />
                    </span>
                    <span>
                      <strong>{module.label}</strong>
                      <small>{module.note}</small>
                    </span>
                    {module.id === 'inventory' && data.inventory.some(isLowStock) && <em>!</em>}
                  </button>
                ))}
              </nav>
            </div>
          )
        })}

        <div className="sidebar-footer">
          <span className="status-dot" /> API connected &bull; Authenticated<br />
          <small>Role: {role.replace('_', ' ')}</small>
        </div>
      </aside>

      <main className="content" id="main-content" ref={contentRef}>
        {!isAuthorizedForCurrentModule ? (
          <UnauthorizedPage />
        ) : (
          <>
            <header className="content-header">
              <div className="content-header-main">
                <p className="kicker">
                  {activeInfo?.group} / {activeInfo?.label}
                </p>
                <h1>{activeInfo?.label}</h1>
                <p className="subtitle">
                  {role === 'ADMIN'
                    ? 'Administrator console: full authority over order approval, inventory, shipments, and pricing.'
                    : role === 'SALES_PERSON'
                      ? 'Sales operations console: manage client orders, view live stock availability, track fulfillment, and review customer accounts.'
                      : 'Warehouse fulfillment console: manage pick/pack operations and carrier tracking.'}
                </p>
              </div>

              <div className="content-header-actions">
                {/* Top-Right Header Login / User Authentication Component */}
                {isAuthenticated ? (
                  <div className="user-profile-card header-user-profile" id="header-user-profile">
                    <div className="user-profile-info">
                      <div className={`user-avatar ${role.toLowerCase()}`}>
                        {user?.name ? user.name[0].toUpperCase() : 'U'}
                      </div>
                      <div className="user-details">
                        <strong>{user?.name || 'User'}</strong>
                        <span className={`user-role-badge ${role.toLowerCase()}`}>
                          {role.replace('_', ' ')}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="signout-btn header-login-btn"
                      id="header-login-btn"
                      data-testid="header-login-btn"
                      aria-label="Login / Sign Out"
                      onClick={logout}
                      title="Sign out of AquaFoods"
                    >
                      Sign Out
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="header-login-btn login-btn"
                    id="header-login-btn"
                    data-testid="header-login-btn"
                    aria-label="Login"
                    onClick={() => navigate('/login')}
                    title="Sign in to AquaFoods"
                  >
                    <span>Login</span>
                    <svg width="15" height="15" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                      <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
                    </svg>
                  </button>
                )}
              </div>
            </header>

            {error && (
              <div className="alert">
                {error}. Ensure Flask API is running on port 5000.
              </div>
            )}

            {activeModule === 'dashboard' && !loading && (
              <RoleDashboard
                summary={summary}
                data={data}
                onOrderClick={setSelectedOrder}
                onNewOrder={() => setShowOrderForm(true)}
                onResubmitOrder={setResubmittingOrder}
                onNewShipment={handleOpenNewShipment}
                onEditShipment={setEditingShipment}
                onAdvanceShipment={handleAdvanceShipment}
                onReviewOrder={reviewOrder}
                onNavigate={(path) => navigate(path)}
                onRefresh={loadData}
              />
            )}

            {loading ? (
              <div className="empty-state">Loading operations data...</div>
            ) : activeModule === 'dashboard' ? null : (
              <ModuleView
                active={activeModule}
                data={data}
                loading={loading}
                error={error}
                onOrderClick={setSelectedOrder}
                onNewOrder={() => setShowOrderForm(true)}
                onPriceChange={openPriceHistory}
                onPayment={() => loadData()}
                onUpdateShipment={setEditingShipment}
                onAdvanceShipment={handleAdvanceShipment}
                onNewShipment={() => handleOpenNewShipment()}
                canManageShipment={isWarehouse}
                onCustomersSynced={() => loadData()}
                onCustomerAdded={() => loadData()}
                onProductsSynced={() => loadData()}
                onInvoicesChanged={() => loadData()}
                onDeleteOrderClick={setDeletingOrder}
              />
            )}
          </>
        )}
      </main>

      {/* Order Details Modal */}
      {selectedOrder && (
        <OrderDetails
          order={selectedOrder}
          shipments={data.shipments}
          invoices={data.invoices || []}
          onClose={() => setSelectedOrder(null)}
          onReview={reviewOrder}
          onStageShipment={handleStageFromOrder}
          onResubmitClick={setResubmittingOrder}
          onDeleteClick={setDeletingOrder}
        />
      )}

      {/* Product Price Modal */}
      {selectedProduct && (
        <PriceModal
          product={selectedProduct}
          history={priceHistory}
          onClose={() => setSelectedProduct(null)}
          onSave={saveProductPrice}
        />
      )}

      {/* New Order Modal */}
      {showOrderForm && (
        <OrderForm
          customers={data.customers}
          products={data.products}
          warehouses={data.warehouses}
          inventory={data.inventory}
          onClose={() => setShowOrderForm(false)}
          onCreated={() => {
            setShowOrderForm(false)
            loadData()
          }}
        />
      )}


      {/* Order Resubmit Modal */}
      {resubmittingOrder && (
        <OrderResubmitModal
          order={resubmittingOrder}
          warehouses={data.warehouses}
          onClose={() => setResubmittingOrder(null)}
          onResubmitted={() => {
            setResubmittingOrder(null)
            loadData()
          }}
        />
      )}

      {/* Delete / Cancel Order Confirmation Modal */}
      {deletingOrder && (
        <OrderDeleteModal
          order={deletingOrder}
          invoices={data.invoices || []}
          shipments={data.shipments || []}
          onClose={() => setDeletingOrder(null)}
          onConfirm={(reason) => handleDeleteOrder(deletingOrder.id, reason)}
        />
      )}

      {/* Shipment Modal (Create / Update) */}
      {(showNewShipmentModal || editingShipment) && (
        <ShipmentModal
          shipment={editingShipment}
          approvedOrders={approvedOrders}
          initialOrderId={initialShipmentOrderId}
          onClose={() => {
            setShowNewShipmentModal(false)
            setEditingShipment(null)
            setInitialShipmentOrderId('')
          }}
          onSave={handleSaveShipment}
        />
      )}

      <Chatbot />
    </div>
  )
}

function HomeWrapper() {
  const { isAuthenticated } = useAuth()

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />
  }

  return <WelcomePage />
}

function LoginWrapper() {
  const { isAuthenticated } = useAuth()

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />
  }

  return <LoginPage />
}

export default function App() {
  return (
    <Routes>
      {/* Public Welcome / Landing Page */}
      <Route path="/" element={<HomeWrapper />} />
      <Route path="/welcome" element={<HomeWrapper />} />

      {/* Public Authentication Pages */}
      <Route path="/login" element={<LoginWrapper />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/unauthorized" element={<UnauthorizedPage />} />

      {/* Protected Operations Application */}
      <Route
        path="/*"
        element={
          <ProtectedRoute>
            <OperationsConsole />
          </ProtectedRoute>
        }
      />
    </Routes>
  )
}
