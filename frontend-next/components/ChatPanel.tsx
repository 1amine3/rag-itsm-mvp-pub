'use client'

import {
  useRef,
  useEffect,
  useState,
  type KeyboardEvent,
} from 'react'
import type { Message } from '@/types'
import MessageBubble from './MessageBubble'
import SkeletonLoader from './SkeletonLoader'

interface ChatPanelProps {
  messages: Message[]
  isLoading: boolean
  onSend: (text: string) => void
  onRate?: (messageId: string, rating: 1 | -1, comment?: string) => void
}

const SUGGESTIONS = [
  'Combien de tickets sont ouverts ?',
  'Quels sont les statuts disponibles ?',
  'Résumé des tickets par catégorie',
]

export default function ChatPanel({
  messages,
  isLoading,
  onSend,
  onRate,
}: ChatPanelProps) {
  const [input, setInput] = useState('')
  const bottomRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // Auto-scroll on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isLoading])

  // Focus input on mount
  useEffect(() => {
    textareaRef.current?.focus()
  }, [])

  function handleSubmit(e?: React.BaseSyntheticEvent) {
    e?.preventDefault()
    if (!input.trim() || isLoading) return
    onSend(input)
    setInput('')
    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit()
    }
  }

  const showEmptyState =
    messages.length <= 1 && messages[0]?.isGreeting

  return (
    <div className="flex flex-col h-full">
      {/* ─── Messages area ─────────────────────────────── */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-8 lg:px-16 py-8">
        {showEmptyState ? (
          <div className="flex flex-col items-center justify-center h-full max-w-md mx-auto text-center">
            <h2 className="text-xl font-semibold text-[var(--text-primary)] mb-2">
              ATLASCLOUD Support
            </h2>
            <p className="text-sm text-[var(--text-secondary)] mb-8 leading-relaxed">
              Posez vos questions sur les tickets, procédures, ou statistiques.
              Les réponses sont générées à partir de votre base de données.
            </p>

            {/* Suggestion cards */}
            <div className="w-full space-y-2">
              {SUGGESTIONS.map((s, i) => (
                <button
                  key={i}
                  onClick={() => {
                    setInput(s)
                    textareaRef.current?.focus()
                  }}
                  className="w-full text-left text-sm px-5 py-3.5 rounded-2xl border border-[var(--border)] bg-[var(--surface-solid)] text-[var(--text-secondary)] shadow-sm hover:shadow-md hover:-translate-y-0.5 hover:border-[var(--accent)] hover:text-[var(--accent)] transition-all duration-300 ease-out cursor-pointer"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="max-w-3xl mx-auto space-y-6">
            {messages.map((msg) => (
              <MessageBubble key={msg.id} message={msg} onRate={onRate} />
            ))}
            {isLoading && <SkeletonLoader />}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      {/* ─── Input bar (Glassmorphism) ─────────────────── */}
      <div className="border-t border-white/20 bg-white/60 backdrop-blur-xl shadow-[0_-4px_24px_rgba(0,0,0,0.02)] relative z-10">
        <form
          onSubmit={handleSubmit}
          className="max-w-3xl mx-auto flex items-end gap-3 px-4 sm:px-8 lg:px-16 py-5"
        >
          <div className="flex-1 relative">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Posez votre question..."
              rows={1}
              className="w-full resize-none rounded-2xl border border-[var(--border)] bg-[var(--surface-solid)] px-5 py-3.5 text-sm text-[var(--text-primary)] placeholder-[var(--text-tertiary)] outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 shadow-sm transition-all leading-relaxed max-h-32 overflow-y-auto"
            />
          </div>
          <button
            type="submit"
            disabled={!input.trim() || isLoading}
            className="h-[48px] w-[48px] flex-shrink-0 rounded-2xl bg-gradient-to-br from-violet-600 to-indigo-600 text-white flex items-center justify-center hover:from-violet-500 hover:to-indigo-500 shadow-md shadow-violet-500/25 disabled:opacity-40 disabled:shadow-none disabled:cursor-not-allowed hover:-translate-y-0.5 active:translate-y-0 transition-all duration-200 cursor-pointer"
            aria-label="Envoyer"
          >
            <svg
              className="h-4 w-4"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={2}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M5 12h14M12 5l7 7-7 7"
              />
            </svg>
          </button>
        </form>
        <p className="text-center text-[10px] text-[var(--text-tertiary)] pb-3 -mt-1">
          Les réponses sont générées à partir de vos données GLPI.
        </p>
      </div>
    </div>
  )
}
