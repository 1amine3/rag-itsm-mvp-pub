'use client'

import Markdown from 'react-markdown'
import type { Message } from '@/types'
import SourcesDrawer from './SourcesDrawer'
import FeedbackButtons from './FeedbackButtons'

interface MessageBubbleProps {
  message: Message
  onRate?: (messageId: string, rating: 1 | -1, comment?: string) => void
}

export default function MessageBubble({ message, onRate }: MessageBubbleProps) {
  const isUser = message.role === 'user'
  // Feedback visible uniquement sur les réponses assistant qui ont un responseId
  // (donc pas le message de bienvenue, pas les messages d'erreur réseau).
  const canRate = !isUser && !message.isGreeting && !!message.responseId

  return (
    <div
      className={`flex gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}
    >
      {/* Assistant avatar */}
      {!isUser && (
        <div className="flex-shrink-0 mt-0.5">
          <div className="h-7 w-7 rounded-full bg-[var(--border)] flex items-center justify-center">
            <span className="text-xs font-semibold text-[var(--text-secondary)]">
              S
            </span>
          </div>
        </div>
      )}

      {/* Bubble */}
      <div
        className={`max-w-[75%] min-w-[40px] px-5 py-3.5 ${
          isUser
            ? 'bg-gradient-to-br from-violet-600 to-indigo-600 text-white rounded-3xl rounded-tr-md shadow-md shadow-violet-500/10'
            : 'bg-[var(--surface-solid)] border border-[var(--border)] rounded-3xl rounded-tl-md shadow-sm'
        }`}
      >
        {isUser ? (
          <p className="text-sm leading-relaxed whitespace-pre-wrap">
            {message.content}
          </p>
        ) : (
          <div className="prose-chat text-sm text-[var(--text-primary)]">
            <Markdown>{message.content}</Markdown>
            {message.sources && message.sources.length > 0 && (
              <SourcesDrawer sources={message.sources} />
            )}
            {canRate && onRate && (
              <FeedbackButtons
                rating={message.rating}
                pending={message.feedbackPending}
                onRate={(rating, comment) => onRate(message.id, rating, comment)}
              />
            )}
          </div>
        )}
      </div>

      {/* User avatar */}
      {isUser && (
        <div className="flex-shrink-0 mt-0.5">
          <div className="h-7 w-7 rounded-full bg-[var(--text-primary)] flex items-center justify-center">
            <span className="text-xs font-semibold text-white">V</span>
          </div>
        </div>
      )}
    </div>
  )
}
