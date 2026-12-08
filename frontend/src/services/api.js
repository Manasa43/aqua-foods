const DEFAULT_PRODUCTION_API_URL = 'https://aqua-foods-backend.onrender.com'

export function normalizeApiBase(rawUrl) {
  return String(rawUrl || '')
    .trim()
    .replace(/\/+$/, '')
    .replace(/\/api$/i, '')
}

export function resolveApiBase() {
  const envUrl = typeof import.meta !== 'undefined' ? import.meta?.env?.VITE_API_URL : undefined
  const isProd = typeof import.meta !== 'undefined' && Boolean(import.meta?.env?.PROD)

  // When VITE_API_URL is explicitly configured and non-empty
  if (typeof envUrl === 'string' && envUrl.trim()) {
    const trimmed = envUrl.trim()
    // Fail-closed security guard: Production builds must never embed localhost
    if (isProd && (trimmed.includes('localhost') || trimmed.includes('127.0.0.1'))) {
      throw new Error(
        `[SECURITY CONFIG ERROR] Production build contains localhost API URL: '${trimmed}'. ` +
        `Production builds must target the production domain or use same-origin relative URLs.`
      )
    }
    // Remove trailing slashes and any trailing /api to prevent /api/api/... duplication
    return normalizeApiBase(trimmed)
  }

  // In production mode with no VITE_API_URL provided, target the deployed Render backend
  if (isProd) {
    return DEFAULT_PRODUCTION_API_URL
  }

  // In development mode, default to local backend
  return 'http://localhost:5000'
}

export const apiBase = resolveApiBase()

export function buildApiUrl(path, base = apiBase) {
  const normalizedBase = normalizeApiBase(base)
  const rawPath = String(path || '')
  const normalizedPath = rawPath.startsWith('/') ? rawPath : `/${rawPath}`
  if (
    normalizedBase.endsWith('/api') &&
    (normalizedPath === '/api' || normalizedPath.startsWith('/api/'))
  ) {
    return `${normalizedBase}${normalizedPath.slice(4)}`
  }
  return `${normalizedBase}${normalizedPath}`
}

const TOKEN_KEY = 'abc_auth_token'
const USER_KEY = 'abc_auth_user'

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function setStoredToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
}

export function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function setStoredUser(user) {
  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user))
  } else {
    localStorage.removeItem(USER_KEY)
  }
}

export function clearStoredAuth() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

const REMEMBERED_EMAIL_KEY = 'aquafoods_remembered_email'

export function getRememberedEmail() {
  try {
    // Purge any legacy stored password credential keys
    localStorage.removeItem('aquafoods_remembered_login')
    localStorage.removeItem('aquaseafoods_remembered_login')
    let saved =
      localStorage.getItem(REMEMBERED_EMAIL_KEY) ||
      localStorage.getItem('aquaseafoods_remembered_email') ||
      ''
    if (saved && saved.includes('aquaseafoods')) {
      saved = saved.replace('aquaseafoods', 'aquafoods')
      localStorage.setItem(REMEMBERED_EMAIL_KEY, saved)
    }
    localStorage.removeItem('aquaseafoods_remembered_email')
    return saved
  } catch {
    return ''
  }
}

export function setRememberedEmail(email) {
  try {
    localStorage.removeItem('aquafoods_remembered_login')
    localStorage.removeItem('aquaseafoods_remembered_login')
    localStorage.removeItem('aquaseafoods_remembered_email')
    if (email && typeof email === 'string' && email.trim()) {
      const normalized = email.trim().replace('aquaseafoods', 'aquafoods')
      localStorage.setItem(REMEMBERED_EMAIL_KEY, normalized)
    } else {
      localStorage.removeItem(REMEMBERED_EMAIL_KEY)
    }
  } catch {
    // ignore storage quota / sandbox errors
  }
}

export function clearRememberedEmail() {
  try {
    localStorage.removeItem(REMEMBERED_EMAIL_KEY)
    localStorage.removeItem('aquaseafoods_remembered_email')
    localStorage.removeItem('aquafoods_remembered_login')
    localStorage.removeItem('aquaseafoods_remembered_login')
  } catch {
    // ignore
  }
}

export async function apiRequest(path, options = {}) {
  const token = getStoredToken()
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  }

  if (token && !headers.Authorization) {
    headers.Authorization = `Bearer ${token}`
  }

  let response
  try {
    response = await fetch(buildApiUrl(path), {
      ...options,
      headers,
    })
  } catch (err) {
    if (err.name === 'TypeError' || err.message?.includes('fetch')) {
      const targetMsg = apiBase ? `on ${apiBase}` : 'backend API'
      throw new Error(
        `Unable to connect to the backend server. Please ensure the ${targetMsg} is reachable.`
      )
    }
    throw err
  }

  if (!response.ok) {
    let errorMsg = `Request failed: ${response.status}`
    let errData = null
    try {
      errData = await response.json()
      if (errData?.error) errorMsg = errData.error
      else if (errData?.response) errorMsg = errData.response
      else if (errData?.message) errorMsg = errData.message
    } catch {
      // fallback
    }

    if (response.status === 401) {
      // Clear token if expired or unauthorized
      clearStoredAuth()
      window.dispatchEvent(new CustomEvent('auth:unauthorized', { detail: { error: errorMsg } }))
    }

    const error = new Error(errorMsg)
    error.status = response.status
    error.data = errData
    throw error
  }

  return response.json()
}

// Master Data
export const loadMasterData = () => apiRequest('/api/master-data')

// Chatbot
export async function sendChatMessage(message, history = []) {
  return apiRequest('/api/chat', {
    method: 'POST',
    body: JSON.stringify({ message, history }),
  })
}

// Auth APIs
export async function loginApi(email, password) {
  const data = await apiRequest('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  })
  if (data?.token) {
    setStoredToken(data.token)
    setStoredUser(data.user)
  }
  return data
}

export async function logoutApi() {
  try {
    await apiRequest('/api/auth/logout', { method: 'POST' })
  } catch {
    // ignore network errors on logout
  } finally {
    clearStoredAuth()
  }
}

export async function getMeApi() {
  return apiRequest('/api/auth/me')
}

export async function forgotPasswordApi(email) {
  return apiRequest('/api/auth/forgot-password', {
    method: 'POST',
    body: JSON.stringify({ email }),
  })
}

export async function resetPasswordApi(token, password) {
  return apiRequest('/api/auth/reset-password', {
    method: 'POST',
    body: JSON.stringify({ token, password }),
  })
}

// User Management (Admin Only)
export async function fetchUsersApi(role = '') {
  const query = role ? `?role=${encodeURIComponent(role)}` : ''
  return apiRequest(`/api/auth/users${query}`)
}

export async function createUserApi(payload) {
  return apiRequest('/api/auth/users', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateUserApi(userId, payload) {
  return apiRequest(`/api/auth/users/${userId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function fetchAdminsApi() {
  return apiRequest('/api/auth/admins')
}

export async function createAdminApi(payload) {
  return apiRequest('/api/auth/admins', {
    method: 'POST',
    body: JSON.stringify({ ...payload, role: 'ADMIN' }),
  })
}

export async function updateAdminApi(userId, payload) {
  return apiRequest(`/api/auth/admins/${userId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function adminResetPasswordApi(userId, password) {
  return apiRequest(`/api/auth/users/${userId}/reset-password`, {
    method: 'POST',
    body: JSON.stringify({ password }),
  })
}


// Order Operations
export async function approveOrderApi(orderId) {
  return apiRequest(`/api/orders/${orderId}/approve`, {
    method: 'POST',
  })
}

export async function rejectOrderApi(orderId, reason) {
  return apiRequest(`/api/orders/${orderId}/reject`, {
    method: 'POST',
    body: JSON.stringify({ reason, rejection_reason: reason }),
  })
}

export async function reviewOrderApi(orderId, decision, reason) {
  return apiRequest(`/api/orders/${orderId}/review`, {
    method: 'PATCH',
    body: JSON.stringify({ decision, reason, rejection_reason: reason }),
  })
}

export async function resubmitOrderApi(orderId, payload) {
  return apiRequest(`/api/orders/${orderId}/resubmit`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function deleteOrderApi(orderId, reason) {
  return apiRequest(`/api/orders/${orderId}`, {
    method: 'DELETE',
    body: JSON.stringify({ reason }),
  })
}

export async function fetchOrderDetailsApi(orderId) {
  return apiRequest(`/api/orders/${orderId}/details`)
}

export async function fetchInventoryMovementsApi(filters = {}) {
  const params = new URLSearchParams()
  if (filters.orderId) params.set('order_id', filters.orderId)
  if (filters.productId) params.set('product_id', filters.productId)
  if (filters.warehouseId) params.set('warehouse_id', filters.warehouseId)
  const qs = params.toString()
  return apiRequest(`/api/inventory/movements${qs ? `?${qs}` : ''}`)
}

// Notifications
export async function fetchNotificationsApi() {
  return apiRequest('/api/notifications')
}

export async function markNotificationReadApi(id) {
  return apiRequest(`/api/notifications/${id}/read`, {
    method: 'PATCH',
  })
}

// Warehouse & Shipments
export async function createShipmentApi(payload) {
  return apiRequest('/api/shipments', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateShipmentApi(shipmentId, payload) {
  return apiRequest(`/api/shipments/${shipmentId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function advanceShipmentApi(shipmentId, payload = {}) {
  return apiRequest(`/api/shipments/${shipmentId}/advance`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function dispatchShipmentApi(shipmentId, payload = {}) {
  return apiRequest(`/api/shipments/${shipmentId}/dispatch`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function deliverShipmentApi(shipmentId, payload = {}) {
  return apiRequest(`/api/shipments/${shipmentId}/deliver`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

// Customer Management
export async function createCustomerApi(payload) {
  return apiRequest('/api/customers', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

// QuickBooks Integration (Admin Only)
export function getQboConnectUrl() {
  return buildApiUrl('/api/quickbooks/connect')
}

export async function getQboStatusApi() {
  return apiRequest('/api/quickbooks/status')
}

export async function fetchQboCustomersApi(limit = 10, startPosition = 1) {
  const params = new URLSearchParams({
    limit: String(limit),
    start_position: String(startPosition),
  })
  return apiRequest(`/api/quickbooks/customers?${params.toString()}`)
}

export async function syncSingleCustomerToQboApi(customerId) {
  return apiRequest(`/api/quickbooks/customers/${encodeURIComponent(customerId)}/sync`, {
    method: 'POST',
  })
}

export async function syncAllCustomersToQboApi() {
  return apiRequest('/api/quickbooks/customers/sync', {
    method: 'POST',
  })
}

// QuickBooks Product Mapping & Invoice Synchronization (Phase 4)
export async function fetchInvoicesApi() {
  return apiRequest('/api/invoices')
}

export async function syncInvoiceToQboApi(invoiceId) {
  return apiRequest(`/api/invoices/${encodeURIComponent(invoiceId)}/sync`, {
    method: 'POST',
  })
}

export async function syncPendingInvoicesToQboApi(maxJobs = 25) {
  return apiRequest('/api/quickbooks/invoices/sync-pending', {
    method: 'POST',
    body: JSON.stringify({ max_jobs: maxJobs }),
  })
}

export async function fetchQboItemsApi(limit = 100, startPosition = 1) {
  const params = new URLSearchParams({
    limit: String(limit),
    start_position: String(startPosition),
  })
  return apiRequest(`/api/quickbooks/items?${params.toString()}`)
}

export async function syncSingleProductToQboApi(productId) {
  return apiRequest(`/api/quickbooks/products/${encodeURIComponent(productId)}/sync`, {
    method: 'POST',
  })
}

export async function syncAllProductsToQboApi() {
  return apiRequest('/api/quickbooks/products/sync', {
    method: 'POST',
  })
}

export async function mapProductToQboItemApi(productId, qboItemId) {
  return apiRequest(`/api/quickbooks/products/${encodeURIComponent(productId)}/mapping`, {
    method: 'PUT',
    body: JSON.stringify({ qbo_item_id: qboItemId }),
  })
}

export async function fetchQboOutboxApi(status = '') {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return apiRequest(`/api/quickbooks/outbox${query}`)
}

export async function fetchPaymentsApi() {
  return apiRequest('/api/payments')
}

export async function fetchAccountsApi() {
  return apiRequest('/api/accounts')
}

export async function syncQboPaymentsApi(full = false, paymentId = null) {
  const params = new URLSearchParams()
  if (full) params.set('full', 'true')
  if (paymentId) params.set('payment_id', paymentId)
  const qs = params.toString() ? `?${params.toString()}` : ''
  return apiRequest(`/api/quickbooks/payments/sync${qs}`, {
    method: 'POST',
  })
}

export async function fetchQboPaymentSyncStateApi() {
  return apiRequest('/api/quickbooks/payments/sync-state')
}

export async function syncSingleQboPaymentApi(paymentId) {
  return apiRequest(`/api/quickbooks/payments/${encodeURIComponent(paymentId)}/sync`, {
    method: 'POST',
  })
}
