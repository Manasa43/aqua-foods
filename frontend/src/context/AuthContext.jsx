/* eslint-disable react-refresh/only-export-components, react/prop-types */
import { createContext, useContext, useEffect, useState } from 'react'
import {
  clearStoredAuth,
  getMeApi,
  getStoredToken,
  getStoredUser,
  loginApi,
  logoutApi,
  setStoredUser,
} from '../services/api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => getStoredToken())
  const [user, setUser] = useState(() => getStoredUser())
  const [loading, setLoading] = useState(true)

  // Verify session on mount if token exists
  useEffect(() => {
    let isMounted = true

    async function verifySession() {
      const currentToken = getStoredToken()
      if (!currentToken) {
        if (isMounted) {
          setUser(null)
          setLoading(false)
        }
        return
      }

      try {
        const response = await getMeApi()
        if (isMounted && response?.user) {
          setUser(response.user)
          setStoredUser(response.user)
        }
      } catch {
        // Token invalid or expired
        if (isMounted) {
          clearStoredAuth()
          setToken(null)
          setUser(null)
        }
      } finally {
        if (isMounted) {
          setLoading(false)
        }
      }
    }

    verifySession()

    // Listen for 401 unauthorized events from any api call
    const handleUnauthorized = () => {
      setToken(null)
      setUser(null)
      clearStoredAuth()
    }

    window.addEventListener('auth:unauthorized', handleUnauthorized)
    return () => {
      isMounted = false
      window.removeEventListener('auth:unauthorized', handleUnauthorized)
    }
  }, [])

  const login = async (email, password) => {
    const data = await loginApi(email, password)
    setToken(data.token)
    setUser(data.user)
    return data.user
  }

  const logout = async () => {
    try {
      await logoutApi()
    } finally {
      setToken(null)
      setUser(null)
    }
  }

  const role = user?.role || ''
  const isAdmin = role === 'ADMIN'
  const isSales = role === 'SALES_PERSON'
  const isWarehouse = role === 'WAREHOUSE_PERSON'

  const value = {
    user,
    token,
    isAuthenticated: Boolean(token && user),
    loading,
    login,
    logout,
    role,
    isAdmin,
    isSales,
    isWarehouse,
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
