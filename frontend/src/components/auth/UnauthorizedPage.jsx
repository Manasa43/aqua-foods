import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import './Auth.css'

export default function UnauthorizedPage() {
  const { user } = useAuth()
  const navigate = useNavigate()

  const getDestination = () => {
    if (user?.role === 'ADMIN') return '/dashboard'
    if (user?.role === 'SALES_PERSON') return '/orders'
    if (user?.role === 'WAREHOUSE_PERSON') return '/shipments'
    return '/dashboard'
  }

  return (
    <div className="auth-container">
      <div className="unauthorized-card">
        <div className="unauthorized-icon">&times;</div>
        <h1>403 Forbidden</h1>
        <p>You do not have administrative authorization to access this operational view.</p>

        <div className="role-notice">
          <div>
            <strong>Current Account:</strong> {user?.name || 'User'} ({user?.email})
          </div>
          <div style={{ marginTop: '6px' }}>
            <strong>Assigned Role:</strong>{' '}
            <span className={`user-role-badge ${(user?.role || '').toLowerCase()}`}>
              {user?.role || 'None'}
            </span>
          </div>
        </div>

        <button
          type="button"
          className="primary-action"
          style={{ width: '100%', marginTop: '10px' }}
          onClick={() => navigate(getDestination(), { replace: true })}
        >
          Return to My Operations Console
        </button>
      </div>
    </div>
  )
}
