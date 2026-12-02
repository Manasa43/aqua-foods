/* eslint-disable react/prop-types */
import { useState } from 'react'
import {
  canChangeUserRole,
  canDeactivateUser,
  validateUserForm,
} from '../../utils/userManagement'
import Modal from '../common/Modal'

export default function UserModal({
  user,
  defaultRole = 'SALES_PERSON',
  currentUserId = null,
  activeAdminCount = 0,
  onClose,
  onSave,
}) {
  const isEditing = Boolean(user)

  const [name, setName] = useState(user?.name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [role, setRole] = useState(user?.role || defaultRole)
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isActive, setIsActive] = useState(user ? user.is_active : true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const roleGuard = canChangeUserRole(user, currentUserId, activeAdminCount)
  const deactivateGuard = canDeactivateUser(user, currentUserId, activeAdminCount)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    const validationError = validateUserForm({
      name,
      email,
      password,
      role,
      isEditing,
    })
    if (validationError) {
      setError(validationError)
      return
    }

    setSubmitting(true)
    try {
      if (isEditing) {
        await onSave({
          id: user.id,
          name: name.trim(),
          role,
          is_active: isActive,
        })
      } else {
        await onSave({
          name: name.trim(),
          email: email.trim().toLowerCase(),
          role,
          password,
        })
      }
      onClose()
    } catch (err) {
      setError(err.message || 'Operation failed. Please try again.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      title={
        isEditing
          ? `Edit User: ${user.name}`
          : defaultRole === 'ADMIN'
          ? 'Add Administrator Account'
          : 'Add Platform User'
      }
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="form-grid">
        {error && <div className="full-width form-error">{error}</div>}

        <div className="full-width">
          <label htmlFor="user_name">Full Name</label>
          <input
            id="user_name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Ravi Kumar"
            required
            autoFocus
          />
        </div>

        {!isEditing ? (
          <div className="full-width">
            <label htmlFor="user_email">Work Email</label>
            <input
              id="user_email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="e.g. ravi@company.com"
              required
            />
          </div>
        ) : (
          <div className="full-width">
            <label>Work Email</label>
            <input
              type="text"
              value={user.email}
              disabled
              style={{ background: '#f5f5f5', color: '#666' }}
            />
          </div>
        )}

        <div className="full-width">
          <label htmlFor="user_role">Assigned Platform Role</label>
          <select
            id="user_role"
            value={role}
            onChange={(e) => setRole(e.target.value)}
            style={{
              display: 'block',
              width: '100%',
              marginTop: '7px',
              padding: '11px 12px',
              border: '1px solid #cfd9d7',
              borderRadius: '7px',
              background: isEditing && !roleGuard.allowed ? '#f5f5f5' : '#ffffff',
            }}
            disabled={isEditing && !roleGuard.allowed}
          >
            <option value="SALES_PERSON">Sales Person (Orders & Customers)</option>
            <option value="WAREHOUSE_PERSON">Warehouse Person (Pick/Pack & Shipments)</option>
            <option value="ADMIN">Administrator (Full System & User Management)</option>
          </select>
          <small style={{ display: 'block', marginTop: '5px', color: 'var(--muted)' }}>
            {isEditing && !roleGuard.allowed
              ? roleGuard.reason
              : 'Administrators can manage users, approvals, inventory, QuickBooks sync, and pricing.'}
          </small>
        </div>

        {!isEditing ? (
          <div className="full-width">
            <label htmlFor="user_password">Initial Password</label>
            <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
              <input
                id="user_password"
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 6 characters"
                required
                style={{ paddingRight: '65px' }}
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword(!showPassword)}
                tabIndex={-1}
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
          </div>
        ) : (
          <div className="full-width" style={{ marginTop: '10px' }}>
            <label
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                cursor: isActive && !deactivateGuard.allowed ? 'not-allowed' : 'pointer',
                opacity: isActive && !deactivateGuard.allowed ? 0.75 : 1,
              }}
            >
              <input
                type="checkbox"
                checked={isActive}
                disabled={isActive && !deactivateGuard.allowed}
                onChange={(e) => setIsActive(e.target.checked)}
                style={{ width: 'auto', margin: 0 }}
              />
              <span>Account is Active and allowed to sign in</span>
            </label>
            {isActive && !deactivateGuard.allowed && (
              <small style={{ display: 'block', marginTop: '4px', color: '#991b1b' }}>
                {deactivateGuard.reason}
              </small>
            )}
          </div>
        )}

        <div className="full-width modal-actions" style={{ marginTop: '16px' }}>
          <button type="button" className="secondary-action" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" className="primary-action" disabled={submitting}>
            {submitting
              ? 'Saving...'
              : isEditing
              ? 'Update User'
              : role === 'ADMIN'
              ? 'Create Admin'
              : 'Create User'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
