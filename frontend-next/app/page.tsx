'use client'

import { useState, useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/contexts/AuthContext'
import { useChat } from '@/hooks/useChat'
import Sidebar from '@/components/Sidebar'
import ChatPanel from '@/components/ChatPanel'
import ChangePasswordModal from '@/components/ChangePasswordModal'

export default function Home() {
  const { user, isLoading: authLoading, isAdmin } = useAuth()
  const router = useRouter()
  const {
    messages,
    conversations,
    currentId,
    isLoading,
    sendMessage,
    rateMessage,
    newConversation,
    selectConversation,
    deleteConversation,
  } = useChat()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [showChangePassword, setShowChangePassword] = useState(false)

  // Redirect to login if not authenticated
  useEffect(() => {
    if (!authLoading && !user) {
      router.replace('/login')
    }
  }, [user, authLoading, router])

  // Prompt password change if required
  useEffect(() => {
    if (user?.must_change_password) {
      setShowChangePassword(true)
    }
  }, [user])

  // Loading state
  if (authLoading || !user) {
    return (
      <div className="flex items-center justify-center h-dvh bg-[var(--bg)]">
        <div className="login-spinner" />
      </div>
    )
  }

  return (
    <>
      <div className="flex h-dvh bg-[var(--bg)]">
        {/* Sidebar */}
        <Sidebar
          conversations={conversations}
          currentId={currentId}
          onNewConversation={() => {
            newConversation()
            setSidebarOpen(false)
          }}
          onSelectConversation={(id) => {
            selectConversation(id)
            setSidebarOpen(false)
          }}
          onDeleteConversation={deleteConversation}
          sidebarOpen={sidebarOpen}
          onCloseSidebar={() => setSidebarOpen(false)}
        />

        {/* Main area */}
        <main className="flex-1 flex flex-col min-w-0">
          {/* Top bar (mobile hamburger) */}
          <div className="h-16 flex items-center px-4 border-b border-[var(--border)] bg-[var(--surface-solid)] lg:hidden">
            <button
              onClick={() => setSidebarOpen(true)}
              className="h-8 w-8 flex items-center justify-center rounded-md hover:bg-[var(--border-light)] transition-colors cursor-pointer mr-3"
              aria-label="Menu"
            >
              <svg
                className="h-5 w-5 text-[var(--text-secondary)]"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth={1.5}
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25h16.5"
                />
              </svg>
            </button>
            
            <div className="flex items-center gap-2">
              <img src="/ATLASCLOUD.png" alt="ATLASCLOUD" className="h-6 w-auto object-contain" />
              <span className="text-sm font-bold tracking-tight text-[var(--text-primary)]">
                Support
              </span>
            </div>
          </div>

          {/* Chat */}
          <ChatPanel
            messages={messages}
            isLoading={isLoading}
            onSend={sendMessage}
            onRate={rateMessage}
          />
        </main>
      </div>

      {/* Change Password Modal */}
      {showChangePassword && (
        <ChangePasswordModal
          forced={!!user?.must_change_password}
          onClose={() => setShowChangePassword(false)}
        />
      )}
    </>
  )
}
