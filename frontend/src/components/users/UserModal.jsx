/* eslint-disable react/prop-types */
import { useState } from 'react'
import Modal from '../common/Modal'

export default function UserModal({ user, onClose, onSave }) {
  const isEditing = Boolean(user)

  const [name, setName] = useState(user?.name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [role, setRole] = useState(user?.role || 'SALES_PERSON')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isActive, setIsActive] = useState(user ? user.is_active : true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    if (!name.trim()) {
      setError('Name is required')
      return
    }

    if (!isEditing) {
      if (!email.trim() || !/\S+@\S+\.\S+/.test(email.trim())) {
        setError('A valid work email is required')
        return
      }
      if (!password || password.length < 6) {
        setError('Password must be at least 6 characters in length')
        return
      }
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
      title={isEditing ? `Edit User: ${user.name}` : 'Add Platform User'}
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
              background: '#ffffff',
            }}
            disabled={isEditing && user.role === 'ADMIN'}
          >
            <option value="SALES_PERSON">Sales Person (Orders & Customers)</option>
            <option value="WAREHOUSE_PERSON">Warehouse Person (Pick/Pack & Shipments)</option>
            {isEditing && user.role === 'ADMIN' && (
              <option value="ADMIN">Administrator (System-level)</option>
            )}
          </select>
          <small style={{ display: 'block', marginTop: '5px', color: 'var(--muted)' }}>
            Note: Administrators cannot approve orders as Sales or Warehouse users. Roles determine API authorization.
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
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                style={{ width: 'auto', margin: 0 }}
              />
              <span>Account is Active and allowed to sign in</span>
            </label>
          </div>
        )}

        <div className="full-width modal-actions" style={{ marginTop: '16px' }}>
          <button type="button" className="secondary-action" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" className="primary-action" disabled={submitting}>
            {submitting ? 'Saving...' : isEditing ? 'Update User' : 'Create User'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
