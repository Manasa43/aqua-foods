import { useEffect, useState } from 'react'
import {
  createUserApi,
  fetchUsersApi,
  updateUserApi,
} from '../../services/api'
import AdminResetPasswordModal from './AdminResetPasswordModal'
import UserModal from './UserModal'

export default function UserManagement() {
  const [users, setUsers] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notification, setNotification] = useState('')
  const [filterRole, setFilterRole] = useState('ALL')
  const [searchQuery, setSearchQuery] = useState('')

  const [showAddModal, setShowAddModal] = useState(false)
  const [editingUser, setEditingUser] = useState(null)
  const [resettingUser, setResettingUser] = useState(null)

  const loadUsers = async () => {
    setLoading(true)
    setError('')
    try {
      const response = await fetchUsersApi()
      setUsers(response.users || [])
    } catch (err) {
      setError(err.message || 'Failed to load user roster')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadUsers()
  }, [])

  const handleCreateUser = async (payload) => {
    await createUserApi(payload)
    setNotification(`User account created successfully for ${payload.name}`)
    await loadUsers()
  }

  const handleUpdateUser = async (payload) => {
    await updateUserApi(payload.id, {
      name: payload.name,
      role: payload.role,
      is_active: payload.is_active,
    })
    setNotification(`User account updated successfully for ${payload.name}`)
    await loadUsers()
  }

  const handleToggleStatus = async (user) => {
    const newStatus = !user.is_active
    const actionLabel = newStatus ? 'activate' : 'deactivate'
    if (
      !window.confirm(
        `Are you sure you want to ${actionLabel} ${user.name}'s account?`
      )
    ) {
      return
    }

    try {
      await updateUserApi(user.id, { is_active: newStatus })
      setNotification(
        `User ${user.name} is now ${newStatus ? 'Active' : 'Inactive'}`
      )
      await loadUsers()
    } catch (err) {
      setError(err.message || 'Failed to update user status')
    }
  }

  const filteredUsers = users.filter((u) => {
    const matchesRole =
      filterRole === 'ALL'
        ? true
        : filterRole === 'INACTIVE'
        ? !u.is_active
        : u.role === filterRole
    const matchesSearch =
      !searchQuery ||
      u.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      u.email.toLowerCase().includes(searchQuery.toLowerCase())
    return matchesRole && matchesSearch
  })

  const adminCount = users.filter((u) => u.role === 'ADMIN').length
  const salesCount = users.filter((u) => u.role === 'SALES_PERSON').length
  const warehouseCount = users.filter((u) => u.role === 'WAREHOUSE_PERSON').length
  const inactiveCount = users.filter((u) => !u.is_active).length

  return (
    <div style={{ display: 'grid', gap: '20px' }}>
      {/* KPI Cards for User Management */}
      <section className="kpi-grid" style={{ marginBottom: 0 }}>
        <article className="kpi-card">
          <span className="kpi-label">Total Users</span>
          <strong>{users.length}</strong>
          <small>registered team members</small>
        </article>
        <article className="kpi-card success">
          <span className="kpi-label">Sales Team</span>
          <strong>{salesCount}</strong>
          <small>SALES_PERSON accounts</small>
        </article>
        <article className="kpi-card warning">
          <span className="kpi-label">Warehouse Logistics</span>
          <strong>{warehouseCount}</strong>
          <small>WAREHOUSE_PERSON accounts</small>
        </article>
        <article className="kpi-card">
          <span className="kpi-label">Administrators</span>
          <strong>{adminCount}</strong>
          <small>ADMIN accounts</small>
        </article>
      </section>

      {/* Notifications */}
      {notification && (
        <div
          style={{
            padding: '12px 16px',
            background: '#ecfdf5',
            border: '1px solid #a7f3d0',
            color: '#065f46',
            borderRadius: '8px',
            fontSize: '0.85rem',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          }}
        >
          <span>✓ {notification}</span>
          <button
            type="button"
            onClick={() => setNotification('')}
            style={{
              background: 'none',
              border: 0,
              color: '#065f46',
              cursor: 'pointer',
              fontWeight: 'bold',
            }}
          >
            ✕
          </button>
        </div>
      )}

      {error && (
        <div className="alert" style={{ margin: 0 }}>
          {error}
        </div>
      )}

      {/* Main Section */}
      <section className="data-section">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '12px',
            padding: '16px 24px',
            borderBottom: '1px solid var(--line)',
            background: '#fafcfb',
          }}
        >
          {/* Role Filters */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
            <button
              type="button"
              className={`quiet-button ${filterRole === 'ALL' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filterRole === 'ALL' ? '#0284c7' : '#ffffff',
                color: filterRole === 'ALL' ? '#ffffff' : 'var(--ink)',
                borderColor: filterRole === 'ALL' ? '#0284c7' : 'var(--line)',
              }}
              onClick={() => setFilterRole('ALL')}
            >
              All ({users.length})
            </button>
            <button
              type="button"
              className={`quiet-button ${filterRole === 'SALES_PERSON' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filterRole === 'SALES_PERSON' ? '#10b981' : '#ffffff',
                color: filterRole === 'SALES_PERSON' ? '#ffffff' : 'var(--ink)',
                borderColor: filterRole === 'SALES_PERSON' ? '#10b981' : 'var(--line)',
              }}
              onClick={() => setFilterRole('SALES_PERSON')}
            >
              Sales ({salesCount})
            </button>
            <button
              type="button"
              className={`quiet-button ${filterRole === 'WAREHOUSE_PERSON' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filterRole === 'WAREHOUSE_PERSON' ? '#f59e0b' : '#ffffff',
                color: filterRole === 'WAREHOUSE_PERSON' ? '#ffffff' : 'var(--ink)',
                borderColor: filterRole === 'WAREHOUSE_PERSON' ? '#f59e0b' : 'var(--line)',
              }}
              onClick={() => setFilterRole('WAREHOUSE_PERSON')}
            >
              Warehouse ({warehouseCount})
            </button>
            <button
              type="button"
              className={`quiet-button ${filterRole === 'ADMIN' ? 'active' : ''}`}
              style={{
                padding: '6px 12px',
                fontSize: '0.8rem',
                background: filterRole === 'ADMIN' ? '#7c3aed' : '#ffffff',
                color: filterRole === 'ADMIN' ? '#ffffff' : 'var(--ink)',
                borderColor: filterRole === 'ADMIN' ? '#7c3aed' : 'var(--line)',
              }}
              onClick={() => setFilterRole('ADMIN')}
            >
              Admins ({adminCount})
            </button>
            {inactiveCount > 0 && (
              <button
                type="button"
                className={`quiet-button ${filterRole === 'INACTIVE' ? 'active' : ''}`}
                style={{
                  padding: '6px 12px',
                  fontSize: '0.8rem',
                  background: filterRole === 'INACTIVE' ? '#e77d47' : '#ffffff',
                  color: filterRole === 'INACTIVE' ? '#ffffff' : 'var(--ink)',
                  borderColor: filterRole === 'INACTIVE' ? '#e77d47' : 'var(--line)',
                }}
                onClick={() => setFilterRole('INACTIVE')}
              >
                Inactive ({inactiveCount})
              </button>
            )}
          </div>

          {/* Search & Add User CTA */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <input
              type="text"
              placeholder="Search by name or email..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{
                padding: '7px 12px',
                fontSize: '0.82rem',
                width: '210px',
                margin: 0,
              }}
            />
            <button
              type="button"
              className="primary-action"
              style={{ padding: '8px 14px', fontSize: '0.82rem', whiteSpace: 'nowrap' }}
              onClick={() => setShowAddModal(true)}
            >
              + Add User
            </button>
          </div>
        </div>

        {/* Users Table */}
        <div className="table-wrap">
          {loading ? (
            <div style={{ padding: '40px', textAlign: 'center', color: 'var(--muted)' }}>
              Loading platform accounts...
            </div>
          ) : filteredUsers.length === 0 ? (
            <div style={{ padding: '40px', textAlign: 'center', color: 'var(--muted)' }}>
              No users found matching the selected filter.
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Team Member</th>
                  <th>Assigned Role</th>
                  <th>Status</th>
                  <th>Member Since</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredUsers.map((u) => {
                  const roleClass = u.role.toLowerCase()
                  const createdDate = u.created_at
                    ? new Date(u.created_at).toLocaleDateString(undefined, {
                        year: 'numeric',
                        month: 'short',
                        day: 'numeric',
                      })
                    : '—'

                  return (
                    <tr key={u.id}>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                          <div
                            className={`user-avatar ${roleClass}`}
                            style={{ width: '34px', height: '34px', fontSize: '0.85rem' }}
                          >
                            {u.name ? u.name[0].toUpperCase() : 'U'}
                          </div>
                          <div>
                            <strong>{u.name}</strong>
                            <span>{u.email}</span>
                          </div>
                        </div>
                      </td>
                      <td>
                        <span className={`user-role-badge ${roleClass}`}>
                          {u.role.replace('_', ' ')}
                        </span>
                      </td>
                      <td>
                        {u.is_active ? (
                          <span
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '5px',
                              padding: '3px 8px',
                              borderRadius: '4px',
                              background: '#ecfdf5',
                              color: '#065f46',
                              fontSize: '0.72rem',
                              fontWeight: 700,
                            }}
                          >
                            <span
                              style={{
                                width: '6px',
                                height: '6px',
                                borderRadius: '50%',
                                background: '#10b981',
                              }}
                            />
                            Active
                          </span>
                        ) : (
                          <span
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '5px',
                              padding: '3px 8px',
                              borderRadius: '4px',
                              background: '#fef2f2',
                              color: '#991b1b',
                              fontSize: '0.72rem',
                              fontWeight: 700,
                            }}
                          >
                            <span
                              style={{
                                width: '6px',
                                height: '6px',
                                borderRadius: '50%',
                                background: '#ef4444',
                              }}
                            />
                            Inactive
                          </span>
                        )}
                      </td>
                      <td>
                        <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>
                          {createdDate}
                        </span>
                      </td>
                      <td>
                        <div
                          style={{
                            display: 'flex',
                            gap: '6px',
                            justifyContent: 'flex-end',
                            alignItems: 'center',
                          }}
                        >
                          <button
                            type="button"
                            className="quiet-button"
                            style={{ padding: '5px 10px', fontSize: '0.75rem' }}
                            onClick={() => setEditingUser(u)}
                            title="Edit User Details"
                          >
                            Edit
                          </button>

                          <button
                            type="button"
                            className="quiet-button"
                            style={{
                              padding: '5px 10px',
                              fontSize: '0.75rem',
                              color: u.is_active ? '#b91c1c' : '#047857',
                              borderColor: u.is_active ? '#fca5a5' : '#a7f3d0',
                            }}
                            onClick={() => handleToggleStatus(u)}
                            title={u.is_active ? 'Deactivate Account' : 'Activate Account'}
                          >
                            {u.is_active ? 'Deactivate' : 'Activate'}
                          </button>

                          <button
                            type="button"
                            className="quiet-button"
                            style={{ padding: '5px 10px', fontSize: '0.75rem' }}
                            onClick={() => setResettingUser(u)}
                            title="Reset User Password"
                          >
                            Reset Password
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </section>

      {/* Add User Modal */}
      {showAddModal && (
        <UserModal
          onClose={() => setShowAddModal(false)}
          onSave={handleCreateUser}
        />
      )}

      {/* Edit User Modal */}
      {editingUser && (
        <UserModal
          user={editingUser}
          onClose={() => setEditingUser(null)}
          onSave={handleUpdateUser}
        />
      )}

      {/* Reset Password Modal */}
      {resettingUser && (
        <AdminResetPasswordModal
          user={resettingUser}
          onClose={() => setResettingUser(null)}
          onSuccess={(msg) => setNotification(msg)}
        />
      )}
    </div>
  )
}
