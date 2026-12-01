import { useState } from 'react'
import { Link } from 'react-router-dom'
import { forgotPasswordApi } from '../../services/api'
import './Auth.css'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [loading, setLoading] = useState(false)
  const [statusMessage, setStatusMessage] = useState('')
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setStatusMessage('')

    if (!email.trim()) {
      setError('Please enter your email address')
      return
    }

    setLoading(true)
    try {
      const result = await forgotPasswordApi(email.trim())
      setStatusMessage(
        result.message ||
          'If an account with that email exists, password reset instructions have been sent.'
      )
    } catch (err) {
      setError(err.message || 'Unable to process your request. Please try again.')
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
          <h1>Reset password</h1>
          <p className="auth-subtitle">
            Enter the work email associated with your account and we’ll send you password reset instructions.
          </p>
        </div>

        {error && (
          <div className="auth-alert error" role="alert">
            <span className="alert-icon">!</span>
            <span>{error}</span>
          </div>
        )}

        {statusMessage && (
          <div className="auth-alert success" role="status">
            <span className="alert-icon">✓</span>
            <div>
              <p>{statusMessage}</p>
            </div>
          </div>
        )}

        {!statusMessage && (
          <form onSubmit={handleSubmit} className="auth-form" noValidate>
            <div className="form-group">
              <label htmlFor="email">Work Email</label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Enter your email"
                autoComplete="email"
                autoFocus
                disabled={loading}
              />
            </div>

            <button
              type="submit"
              className="primary-action auth-submit"
              disabled={loading}
            >
              {loading ? (
                <span className="button-loading">
                  <span className="spinner" /> Generating link...
                </span>
              ) : (
                'Send Reset Instructions'
              )}
            </button>
          </form>
        )}

        <div className="auth-alt-action">
          <Link to="/login" className="text-link">
            &larr; Back to Sign In
          </Link>
        </div>

        <div className="auth-footer">
          <small>Protected cold-chain management system &bull; AquaFoods &copy; 2026</small>
        </div>
      </div>
    </div>
  )
}
