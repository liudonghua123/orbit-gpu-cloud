import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { get, post } from './api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [demoUsers, setDemoUsers] = useState([])
  const [ready, setReady] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const me = await get('/auth/me')
      setUser(me)
      if (me.demo_auth) setDemoUsers(await get('/auth/users'))
      else setDemoUsers([])
      return me
    } catch { return null }
  }, [])

  useEffect(() => {
    refresh().finally(() => setReady(true))
  }, [refresh])

  const login = useCallback(async (username, password) => {
    const result = await post('/auth/login', { username, password })
    localStorage.setItem('orbit-token', result.token)
    setUser(result.user)
    return result.user
  }, [])

  const switchUser = useCallback(async (userId) => {
    const result = await post('/auth/switch', { user_id: userId })
    localStorage.setItem('orbit-token', result.token)
    setUser(result.user)
    return result.user
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('orbit-token')
    setUser(null)
  }, [])

  const can = useCallback((permission) => {
    if (!user) return false
    return user.permissions?.includes('platform:manage') || user.permissions?.includes(permission)
  }, [user])

  const value = useMemo(() => ({
    user, demoUsers, ready, login, switchUser, logout, can, refresh,
    isPlatformAdmin: user?.global_role === 'platform_admin',
    isTenantAdmin: user?.role === 'tenant_admin',
  }), [user, demoUsers, ready, login, switchUser, logout, can, refresh])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)
