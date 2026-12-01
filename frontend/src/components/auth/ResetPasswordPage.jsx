import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { resetPasswordApi } from '../../services/api'
import './Auth.css'

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()

  const initialToken = searchParams.get('token') || ''
  const [token, setToken] = useState(initialToken)
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState('')
  const [validationErrors, setValidationErrors] = useState({})

  const validate = () => {
    const errors = {}
    if (!token.trim()) {
      errors.token = 'Reset token is required'
    }
    if (!password) {
      errors.password = 'New password is required'
    } else if (password.length < 6) {
      errors.password = 'Password must be at least 6 characters'
    }
    if (password !== confirmPassword) {
      errors.confirmPassword = 'Passwords do not match'
    }
    setValidationErrors(errors)
    return Object.keys(errors).length === 0
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    if (!validate()) return

    setLoading(true)
    try {
      await resetPasswordApi(token.trim(), password)
      setSuccess(true)
    } catch (err) {
      setError(err.message || 'Failed to reset password. The link may have expired or already been used.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="auth-container">
      <div className="auth-card">
        <div className="auth-header">
          <div className="auth-logo">
            <div className="brand-mark">A</div>
            <div>
              <strong>AquaFoods</strong>
              <span>Operations Platform</span>
            </div>
          </div>
          <h1>Set new password</h1>
          <p className="auth-subtitle">Create a strong password for your operations console account.</p>
        </div>

        {error && (
          <div className="auth-alert error" role="alert">
            <span className="alert-icon">!</span>
            <span>{error}</span>
          </div>
        )}

        {success ? (
          <div className="auth-alert success" role="status">
            <span className="alert-icon">✓</span>
            <div>
              <p>
                <strong>Password updated successfully!</strong>
              </p>
              <p>Your new password has been securely saved. You can now sign in.</p>
              <button
                type="button"
                className="primary-action auth-submit"
                onClick={() => navigate('/login', { replace: true })}
                style={{ marginTop: '14px' }}
              >
                Sign In With New Password
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="auth-form" noValidate>
            <div className="form-group">
              <label htmlFor="token">Security Reset Token</label>
              <input
                id="token"
                type="text"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste your reset token"
                className={validationErrors.token ? 'input-error' : ''}
                disabled={loading}
              />
              {validationErrors.token && (
                <span className="field-error">{validationErrors.token}</span>
              )}
            </div>

            <div className="form-group">
              <label htmlFor="new-password">New Password</label>
              <div className="password-input-wrap">
                <input
                  id="new-password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 6 characters"
                  className={validationErrors.password ? 'input-error' : ''}
                  autoComplete="new-password"
                  disabled={loading}
                />
                <button
                  type="button"
                  className="password-toggle-btn"
                  onClick={() => setShowPassword(!showPassword)}
                  tabIndex={-1}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  title={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? (
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                      <circle cx="12" cy="12" r="3" />
                    </svg>
                  ) : (
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                      <line x1="1" y1="1" x2="23" y2="23" />
                    </svg>
                  )}
                </button>
              </div>
              {validationErrors.password && (
                <span className="field-error">{validationErrors.password}</span>
              )}
            </div>

            <div className="form-group">
              <label htmlFor="confirm-password">Confirm New Password</label>
              <input
                id="confirm-password"
                type={showPassword ? 'text' : 'password'}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Re-enter new password"
                className={validationErrors.confirmPassword ? 'input-error' : ''}
                autoComplete="new-password"
                disabled={loading}
              />
              {validationErrors.confirmPassword && (
                <span className="field-error">{validationErrors.confirmPassword}</span>
              )}
            </div>

            <button
              type="submit"
              className="primary-action auth-submit"
              disabled={loading}
            >
              {loading ? (
                <span className="button-loading">
                  <span className="spinner" /> Saving password...
                </span>
              ) : (
                'Set New Password'
              )}
            </button>
          </form>
        )}

        <div className="auth-alt-action">
          <Link to="/login" className="text-link">
            &larr; Return to Sign In
          </Link>
        </div>

        <div className="auth-footer">
          <small>Protected cold-chain management system &bull; AquaFoods &copy; 2026</small>
        </div>
      </div>
    </div>
  )
}
