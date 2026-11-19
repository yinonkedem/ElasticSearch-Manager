import { useQueryClient } from '@tanstack/react-query'
import { Spin } from 'antd'
import { createContext, type ReactNode, use, useCallback, useEffect, useMemo, useState } from 'react'
import { Navigate, useLocation } from 'react-router'

import { api, setCsrfToken, setUnauthorizedHandler, unwrap, type Role, type User } from '../api/client'
import { ForbiddenPage } from '../pages/NotFoundPage'
import { t } from '../i18n'
import { forgetAllAccounts } from './applyAccount'

interface AuthState {
  user: User | null
  loading: boolean
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  hasRole: (role: Role) => boolean
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  const signedOut = useCallback(() => {
    setCsrfToken(null)
    setUser(null)
    queryClient.clear()
    forgetAllAccounts() // the Elasticsearch accounts kept for applies
  }, [queryClient])

  useEffect(() => {
    setUnauthorizedHandler(signedOut)
    api
      .GET('/api/auth/me')
      .then(({ data }) => {
        if (data) {
          setCsrfToken(data.csrf_token)
          setUser(data.user)
        }
      })
      .catch(() => undefined)
      .finally(() => setLoading(false))
    return () => setUnauthorizedHandler(null)
  }, [signedOut])

  const login = useCallback(async (username: string, password: string) => {
    const session = unwrap(await api.POST('/api/auth/login', { body: { username, password } }))
    setCsrfToken(session.csrf_token)
    setUser(session.user)
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.POST('/api/auth/logout')
    } finally {
      signedOut()
    }
  }, [signedOut])

  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      login,
      logout,
      hasRole: (role) => !!user && (user.roles.includes('admin') || user.roles.includes(role)),
    }),
    [user, loading, login, logout],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}

export function useAuth(): AuthState {
  const state = use(AuthContext)
  if (!state) throw new Error('useAuth must be used inside <AuthProvider>')
  return state
}

/** Renders children for signed-in users; sends everyone else to the sign-in page. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) {
    return <Spin fullscreen tip={t('Loading…')} />
  }
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return children
}

/** Renders children only for users holding `role` (admins always pass). The API enforces this too. */
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { hasRole } = useAuth()
  return hasRole(role) ? children : <ForbiddenPage />
}
