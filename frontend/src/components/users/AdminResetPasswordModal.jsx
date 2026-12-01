/* eslint-disable react/prop-types */
import { useState } from 'react'
import Modal from '../common/Modal'
import { adminResetPasswordApi } from '../../services/api'

export default function AdminResetPasswordModal({ user, onClose, onSuccess }) {
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    if (!password || password.length < 6) {
      setError('New password must be at least 6 characters long')
      return
    }

    if (password !== confirmPassword) {
      setError('Passwords do not match')
      return
    }

    setLoading(true)
    try {
      await adminResetPasswordApi(user.id, password)
      if (onSuccess) {
        onSuccess(`Password updated successfully for ${user.name}`)
      }
      onClose()
    } catch (err) {
      setError(err.message || 'Failed to reset password')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal title={`Reset Password: ${user.name}`} onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-grid">
        {error && <div className="full-width form-error">{error}</div>}

        <div className="full-width" style={{ padding: '8px 12px', background: '#f5f8f7', borderRadius: '7px' }}>
          <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>User Account:</span>
          <strong style={{ display: 'block', fontSize: '0.9rem', color: 'var(--ink)' }}>{user.name} ({user.email})</strong>
          <span style={{ fontSize: '0.75rem', color: 'var(--green)', fontWeight: 600 }}>Role: {user.role?.replace('_', ' ')}</span>
        </div>

        <div className="full-width">
          <label htmlFor="new_password">New Password</label>
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <input
              id="new_password"
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 6 characters"
              required
              autoFocus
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

        <div className="full-width">
          <label htmlFor="confirm_password">Confirm New Password</label>
          <input
            id="confirm_password"
            type={showPassword ? 'text' : 'password'}
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="Re-enter new password"
            required
          />
        </div>

        <div className="full-width modal-actions" style={{ marginTop: '14px' }}>
          <button type="button" className="secondary-action" onClick={onClose} disabled={loading}>
            Cancel
          </button>
          <button type="submit" className="primary-action" disabled={loading}>
            {loading ? 'Updating Password...' : 'Save New Password'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
