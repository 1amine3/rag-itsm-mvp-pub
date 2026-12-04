'use client'

import { useEffect, useState, useCallback } from 'react'
import { useAuth } from '@/contexts/AuthContext'
import StatusIndicator from './StatusIndicator'
import { getHealth, getStatus } from '@/lib/api'
import type { Conversation } from '@/types'

interface SidebarProps {
  conversations: Conversation[]
  currentId: number | null
  onNewConversation: () => void
  onSelectConversation: (id: number) => void
  onDeleteConversation: (id: number) => void
  sidebarOpen: boolean
  onCloseSidebar: () => void
}

interface SystemInfo {
  online: boolean
  model: string
}

export default function Sidebar({
  conversations,
  currentId,
  onNewConversation,
  onSelectConversation,
  onDeleteConversation,
  sidebarOpen,
  onCloseSidebar,
}: SidebarProps) {
  const { user, isAdmin, logout } = useAuth()
  const [info, setInfo] = useState<SystemInfo>({
    online: false,
    model: '',
  })

  const fetchStatus = useCallback(async () => {
    try {
      const [statusRes, healthRes] = await Promise.all([
        getStatus().catch(() => null),
        getHealth().catch(() => null),
      ])

      setInfo({
        online:
          statusRes?.status === 'online' ||
          healthRes?.status === 'healthy',
        model: statusRes?.llm_model || '',
      })
    } catch {
      setInfo((prev) => ({ ...prev, online: false }))
    }
  }, [])

  useEffect(() => {
    fetchStatus()
    const interval = setInterval(fetchStatus, 30_000)
    return () => clearInterval(interval)
  }, [fetchStatus])

  return (
    <>
      {/* Mobile overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/20 z-30 lg:hidden"
          onClick={onCloseSidebar}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:relative inset-y-0 left-0 z-40 w-[280px] bg-[var(--surface-solid)] border-r border-[var(--border)] flex flex-col transform transition-transform duration-300 ease-in-out shadow-2xl lg:shadow-none ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Header */}
        <div className="h-16 flex items-center justify-between px-5 border-b border-[var(--border)]">
          <div className="flex items-center gap-3">
            <img src="/ATLASCLOUD.png" alt="ATLASCLOUD" className="h-9 w-auto object-contain" />
            <h1 className="text-sm font-bold tracking-tight text-[var(--text-primary)]">
              Support
            </h1>
          </div>
          <button
            onClick={onCloseSidebar}
            className="lg:hidden h-7 w-7 flex items-center justify-center rounded-md hover:bg-[var(--border-light)] transition-colors cursor-pointer"
            aria-label="Fermer"
          >
            <svg className="h-4 w-4 text-[var(--text-secondary)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Nouvelle conversation */}
        <div className="px-5 pt-5">
          <button
            onClick={onNewConversation}
            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 text-sm font-semibold text-white bg-gradient-to-br from-violet-600 to-indigo-600 rounded-xl shadow-md shadow-violet-500/20 hover:shadow-lg hover:-translate-y-0.5 active:translate-y-0 transition-all cursor-pointer"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
            </svg>
            Nouvelle conversation
          </button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-5 space-y-6">
          {/* Conversations */}
          <section>
            <h2 className="text-[11px] font-medium uppercase tracking-wider text-[var(--text-tertiary)] mb-3">
              Conversations
            </h2>
            {conversations.length === 0 ? (
              <p className="text-xs text-[var(--text-tertiary)] italic px-1">
                Aucune conversation. Posez une question pour démarrer.
              </p>
            ) : (
              <div className="space-y-1">
                {conversations.map((c) => {
                  const active = c.id === currentId
                  return (
                    <div
                      key={c.id}
                      className={`group flex items-center gap-2 rounded-xl px-3 py-2 text-sm cursor-pointer transition-colors ${
                        active
                          ? 'bg-[var(--accent)]/10 text-[var(--accent)]'
                          : 'text-[var(--text-secondary)] hover:bg-[var(--border-light)]'
                      }`}
                      onClick={() => onSelectConversation(c.id)}
                    >
                      <svg className="h-4 w-4 flex-shrink-0 opacity-70" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3.75h6m3-9H6.75A2.25 2.25 0 004.5 5.25v13.5A2.25 2.25 0 006.75 21h10.5a2.25 2.25 0 002.25-2.25V8.25L15 3.75z" />
                      </svg>
                      <span className="flex-1 truncate">{c.title}</span>
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          onDeleteConversation(c.id)
                        }}
                        aria-label="Supprimer la conversation"
                        className="opacity-0 group-hover:opacity-100 flex-shrink-0 rounded-md p-1 text-[var(--text-tertiary)] hover:text-red-600 hover:bg-red-50 transition-all"
                      >
                        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </div>
                  )
                })}
              </div>
            )}
          </section>

          {/* User info card */}
          {user && (
            <section className="p-3.5 rounded-2xl bg-gradient-to-br from-[var(--bg)] to-[var(--border-light)] border border-[var(--border)]">
              <div className="flex items-center gap-3">
                {/* Avatar */}
                <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-violet-500 to-indigo-500 flex items-center justify-center text-white text-sm font-bold flex-shrink-0 shadow-sm">
                  {user.username.charAt(0).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-[var(--text-primary)] truncate">
                    {user.username}
                  </p>
                  <p className="text-[11px] text-[var(--text-tertiary)] truncate">
                    {user.email}
                  </p>
                </div>
                <span className={`role-badge ${isAdmin ? 'role-badge--admin' : 'role-badge--user'}`}>
                  {user.role}
                </span>
              </div>
            </section>
          )}

          {/* System status */}
          <section>
            <h2 className="text-[11px] font-medium uppercase tracking-wider text-[var(--text-tertiary)] mb-3">
              Système
            </h2>
            <div className="space-y-3">
              <StatusIndicator
                online={info.online}
                label={info.online ? 'Backend en ligne' : 'Backend hors-ligne'}
                detail={info.model || undefined}
              />
            </div>
          </section>

          {/* Admin navigation */}
          {isAdmin && (
            <section>
              <h2 className="text-[11px] font-medium uppercase tracking-wider text-[var(--text-tertiary)] mb-3">
                Administration
              </h2>
              <div className="space-y-2">
                <a
                  href="/documents"
                  className="flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl text-sm font-medium text-[var(--text-secondary)] bg-[var(--bg)] border border-[var(--border)] hover:border-[var(--accent)] hover:text-[var(--accent)] transition-all duration-200"
                >
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
                  </svg>
                  Base de connaissances
                </a>
                <a
                  href="/admin"
                  className="flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl text-sm font-medium text-[var(--text-secondary)] bg-[var(--bg)] border border-[var(--border)] hover:border-[var(--accent)] hover:text-[var(--accent)] transition-all duration-200"
                >
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M15 19.128a9.38 9.38 0 002.625.372 9.337 9.337 0 004.121-.952 4.125 4.125 0 00-7.533-2.493M15 19.128v-.003c0-1.113-.285-2.16-.786-3.07M15 19.128v.106A12.318 12.318 0 018.624 21c-2.331 0-4.512-.645-6.374-1.766l-.001-.109a6.375 6.375 0 0111.964-3.07M12 6.375a3.375 3.375 0 11-6.75 0 3.375 3.375 0 016.75 0zm8.25 2.25a2.625 2.625 0 11-5.25 0 2.625 2.625 0 015.25 0z" />
                  </svg>
                  Gérer les utilisateurs
                </a>
              </div>
            </section>
          )}
        </div>

        {/* Actions */}
        <div className="p-5 border-t border-[var(--border)] space-y-3 bg-[var(--bg)]/30">
          {/* Logout */}
          <button
            onClick={logout}
            className="w-full text-sm font-medium px-4 py-2.5 rounded-xl flex items-center justify-center gap-2 text-[var(--text-secondary)] border border-[var(--border)] hover:text-red-600 hover:border-red-200 hover:bg-red-50 transition-all cursor-pointer"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 9V5.25A2.25 2.25 0 0013.5 3h-6a2.25 2.25 0 00-2.25 2.25v13.5A2.25 2.25 0 007.5 21h6a2.25 2.25 0 002.25-2.25V15m3 0l3-3m0 0l-3-3m3 3H9" />
            </svg>
            Déconnexion
          </button>
        </div>
      </aside>
    </>
  )
}
