'use client'

import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  type ReactNode,
} from 'react'
import type { AuthUser } from '@/types'
import { loginUser as loginApi, changePassword as changePasswordApi } from '@/lib/api'

// ─── Context shape ──────────────────────────────────────
interface AuthContextType {
  user: AuthUser | null
  token: string | null
  isLoading: boolean
  isAdmin: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

// ─── Provider ───────────────────────────────────────────
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  // Hydrate from localStorage on mount — skip if token is already expired
  useEffect(() => {
    try {
      const storedToken = localStorage.getItem('access_token')
      const storedUser = localStorage.getItem('auth_user')
      if (storedToken && storedUser) {
        // Decode the JWT payload (base64url, no signature check needed client-side)
        const payload = JSON.parse(atob(storedToken.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
        const isExpired = payload.exp && Date.now() / 1000 > payload.exp
        if (isExpired) {
          localStorage.removeItem('access_token')
          localStorage.removeItem('auth_user')
        } else {
          setToken(storedToken)
          setUser(JSON.parse(storedUser))
        }
      }
    } catch {
      // Corrupted storage — clear
      localStorage.removeItem('access_token')
      localStorage.removeItem('auth_user')
    } finally {
      setIsLoading(false)
    }
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const res = await loginApi(email, password)
    const { access_token, user: userData } = res

    localStorage.setItem('access_token', access_token)
    localStorage.setItem('auth_user', JSON.stringify(userData))
    setToken(access_token)
    setUser(userData)
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('access_token')
    localStorage.removeItem('auth_user')
    setToken(null)
    setUser(null)
    window.location.href = '/login'
  }, [])

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) => {
      await changePasswordApi({
        current_password: currentPassword,
        new_password: newPassword,
      })
      // Update must_change_password flag locally
      if (user) {
        const updated = { ...user, must_change_password: false }
        setUser(updated)
        localStorage.setItem('auth_user', JSON.stringify(updated))
      }
    },
    [user]
  )

  const isAdmin = user?.role === 'admin'

  return (
    <AuthContext.Provider
      value={{ user, token, isLoading, isAdmin, login, logout, changePassword }}
    >
      {children}
    </AuthContext.Provider>
  )
}

// ─── Hook ───────────────────────────────────────────────
export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within <AuthProvider>')
  return ctx
}
