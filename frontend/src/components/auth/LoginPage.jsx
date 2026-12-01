import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import {
  clearRememberedEmail,
  getRememberedEmail,
  setRememberedEmail,
} from '../../services/api'
import {
  clearRememberedCredentials,
  getLastRememberedEmail,
  loadRememberedCredentials,
  normalizeEmail,
  saveRememberedCredentials,
} from '../../utils/credentialVault'
import './Auth.css'

export default function LoginPage() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  // Initialize email with last remembered account if available
  const [email, setEmail] = useState(() => getLastRememberedEmail() || getRememberedEmail() || '')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [rememberMe, setRememberMe] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [validationErrors, setValidationErrors] = useState({})

  // Automatically load and populate saved credentials on mount if previously opted in
  useEffect(() => {
    let isMounted = true

    async function initSavedCredentials() {
      const saved = await loadRememberedCredentials()
      if (isMounted && saved) {
        setEmail(saved.email)
        setPassword(saved.password)
        setRememberMe(true)
      } else if (isMounted) {
        const fallbackEmail = getLastRememberedEmail() || getRememberedEmail()
        if (fallbackEmail) {
          setEmail(fallbackEmail)
        }
      }
    }

    initSavedCredentials()

    return () => {
      isMounted = false
    }
  }, [])

  // Handle email changes: switch credentials cleanly per account so they never mix
  const handleEmailChange = async (newEmail) => {
    setEmail(newEmail)
    if (validationErrors.email) {
      setValidationErrors((prev) => ({ ...prev, email: '' }))
    }

    const norm = normalizeEmail(newEmail)
    if (norm) {
      const saved = await loadRememberedCredentials(norm)
      if (saved) {
        setPassword(saved.password)
        setRememberMe(true)
        if (validationErrors.password) {
          setValidationErrors((prev) => ({ ...prev, password: '' }))
        }
        return
      }
    }

    // If typing an unsaved account, reset password and uncheck
    setPassword('')
    setRememberMe(false)
  }

  // Handle Keep me signed in checkbox changes
  const handleRememberMeChange = (checked) => {
    setRememberMe(checked)
    if (!checked) {
      // Clear saved credentials for this login profile immediately
      clearRememberedCredentials(email)
      clearRememberedEmail()
    }
  }

  const validate = () => {
    const errors = {}
    if (!email.trim()) {
      errors.email = 'Email address is required'
    } else if (!/\S+@\S+\.\S+/.test(email.trim())) {
      errors.email = 'Please enter a valid email address'
    }

    if (!password) {
      errors.password = 'Password is required'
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
      await login(email.trim(), password)

      // When Keep me signed in is checked, securely save credentials for autofill on next visit
      if (rememberMe) {
        await saveRememberedCredentials(email.trim(), password)
        setRememberedEmail(email.trim())
      } else {
        clearRememberedCredentials(email.trim())
        clearRememberedEmail()
      }

      const fromPath = location.state?.from?.pathname
      if (fromPath && fromPath !== '/login' && fromPath !== '/unauthorized') {
        navigate(fromPath, { replace: true })
      } else {
        navigate('/dashboard', { replace: true })
      }
    } catch (err) {
      setError(err.message || 'Invalid email or password. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="auth-container">
      {/* Background ambient lighting effects */}
      <div className="auth-ambient-glow glow-1" aria-hidden="true" />
      <div className="auth-ambient-glow glow-2" aria-hidden="true" />

      <div className="auth-card">
        <div style={{ display: 'flex', justifyContent: 'flex-start', marginBottom: '14px' }}>
          <Link to="/" className="back-link-pill" title="Return to Welcome page">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <line x1="19" y1="12" x2="5" y2="12" />
              <polyline points="12 19 5 12 12 5" />
            </svg>
            <span>Welcome Page</span>
          </Link>
        </div>

        <div className="auth-header" style={{ textAlign: 'center', marginBottom: '24px' }}>
          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '46px',
              height: '46px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, #0d9488 0%, #0284c7 100%)',
              color: '#ffffff',
              marginBottom: '12px',
              boxShadow: '0 8px 20px rgba(13, 148, 136, 0.28)',
            }}
            aria-hidden="true"
          >
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M2 12c3-2 6-2 9 0s6 2 9 0" />
              <path d="M2 17c3-2 6-2 9 0s6 2 9 0" />
              <circle cx="17" cy="7" r="3" />
              <path d="M12 2a10 10 0 0 0-4 1" />
            </svg>
          </div>
          <h1 style={{ fontSize: '1.95rem', margin: '0 0 6px', color: '#0c1c2e' }}>Sign In</h1>
          <p className="auth-subtitle" style={{ fontSize: '0.88rem', margin: 0 }}>
            Sign in to your account
          </p>
        </div>

        {error && (
          <div className="auth-alert error" role="alert">
            <span className="alert-icon">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </span>
            <span className="alert-text">{error}</span>
          </div>
        )}

        <form name="login" onSubmit={handleSubmit} className="auth-form" noValidate>
          <div className="form-group">
            <label htmlFor="email">Email</label>
            <div className="input-with-icon">
              <span className="input-lead-icon" aria-hidden="true">
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
                  <polyline points="22,6 12,13 2,6" />
                </svg>
              </span>
              <input
                id="email"
                name="username"
                type="email"
                value={email}
                onChange={(e) => handleEmailChange(e.target.value)}
                placeholder="name@aquafoods.com"
                className={validationErrors.email ? 'input-error' : ''}
                autoComplete="username email"
                autoFocus
                disabled={loading}
              />
            </div>
            {validationErrors.email && (
              <span className="field-error">{validationErrors.email}</span>
            )}
          </div>

          <div className="form-group">
            <div className="label-with-link">
              <label htmlFor="password">Password</label>
              <Link to="/forgot-password" className="text-link">
                Forgot password?
              </Link>
            </div>
            <div className="input-with-icon password-input-wrap">
              <span className="input-lead-icon" aria-hidden="true">
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
                  <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                </svg>
              </span>
              <input
                id="password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (validationErrors.password) {
                    setValidationErrors((prev) => ({ ...prev, password: '' }))
                  }
                }}
                placeholder="Enter your password"
                className={validationErrors.password ? 'input-error' : ''}
                autoComplete="current-password"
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

          <div className="form-remember-row">
            <label className="checkbox-wrap">
              <input
                type="checkbox"
                id="keep-me-signed-in"
                name="keep_me_signed_in"
                checked={rememberMe}
                onChange={(e) => handleRememberMeChange(e.target.checked)}
              />
              <span>Keep me signed in</span>
            </label>
          </div>

          <button
            type="submit"
            className="primary-action auth-submit-btn"
            disabled={loading}
          >
            {loading ? (
              <span className="button-loading">
                <span className="spinner" /> Signing in...
              </span>
            ) : (
              <span className="button-content">
                <span>Sign In</span>
                <svg width="16" height="16" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                  <path fillRule="evenodd" d="M10.293 3.293a1 1 0 011.414 0l6 6a1 1 0 010 1.414l-6 6a1 1 0 01-1.414-1.414L14.586 11H3a1 1 0 110-2h11.586l-4.293-4.293a1 1 0 010-1.414z" clipRule="evenodd" />
                </svg>
              </span>
            )}
          </button>
        </form>

        <div style={{ marginTop: '22px', paddingTop: '16px', borderTop: '1px solid #f1f5f9', textAlign: 'center' }}>
          <Link to="/" className="text-link" style={{ fontSize: '0.84rem' }}>
            &larr; Back to Welcome Page
          </Link>
        </div>
      </div>
    </div>
  )
}
