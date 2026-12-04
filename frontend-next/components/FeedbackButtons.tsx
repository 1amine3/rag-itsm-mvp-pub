'use client'

import { useState } from 'react'

interface FeedbackButtonsProps {
  /** État local optimiste : 1 = 👍, -1 = 👎, null/undefined = pas encore noté */
  rating?: 1 | -1 | null
  /** Désactive les boutons pendant l'appel /feedback */
  pending?: boolean
  /** Callback déclenché au clic. Le hook useChat gère l'optimiste + rollback. */
  onRate: (rating: 1 | -1, comment?: string) => void | Promise<void>
}

export default function FeedbackButtons({
  rating,
  pending,
  onRate,
}: FeedbackButtonsProps) {
  const [showCommentBox, setShowCommentBox] = useState(false)
  const [comment, setComment] = useState('')

  const rated = rating === 1 || rating === -1
  const disabled = pending || false

  const handleUp = () => {
    if (disabled) return
    void onRate(1)
  }

  const handleDown = () => {
    if (disabled) return
    if (rating === -1) return // déjà noté 👎
    setShowCommentBox(true)
  }

  const submitDownWithComment = () => {
    void onRate(-1, comment.trim() || undefined)
    setShowCommentBox(false)
    setComment('')
  }

  const cancelDown = () => {
    setShowCommentBox(false)
    setComment('')
  }

  return (
    <div className="mt-2 flex flex-col gap-2">
      <div className="flex items-center gap-2 text-xs text-[var(--text-tertiary)]">
        <span>Cette réponse vous a-t-elle aidé ?</span>

        <button
          type="button"
          onClick={handleUp}
          disabled={disabled}
          aria-label="Réponse utile"
          className={`rounded-full p-1.5 transition-all
            ${rating === 1
              ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300'
              : 'hover:bg-[var(--border)] text-[var(--text-tertiary)]'}
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
        >
          {/* Icône pouce haut */}
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M7 10v12M15 5.88 14 10h5.83A2 2 0 0 1 21.82 12.34l-2.91 7A2 2 0 0 1 16.92 21H7" />
          </svg>
        </button>

        <button
          type="button"
          onClick={handleDown}
          disabled={disabled}
          aria-label="Réponse non utile"
          className={`rounded-full p-1.5 transition-all
            ${rating === -1
              ? 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300'
              : 'hover:bg-[var(--border)] text-[var(--text-tertiary)]'}
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
        >
          {/* Icône pouce bas */}
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M17 14V2M9 18.12 10 14H4.17A2 2 0 0 1 2.18 11.66l2.91-7A2 2 0 0 1 7.08 3H17" />
          </svg>
        </button>

        {rated && !pending && (
          <span className="text-[var(--text-tertiary)] italic">Merci !</span>
        )}
        {pending && (
          <span className="text-[var(--text-tertiary)] italic">Envoi...</span>
        )}
      </div>

      {/* Textarea optionnelle pour le 👎 */}
      {showCommentBox && (
        <div className="flex flex-col gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-solid)] p-2">
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Qu'est-ce qui n'allait pas ? (optionnel)"
            maxLength={2000}
            rows={2}
            className="w-full resize-none rounded border border-[var(--border)] bg-transparent p-2 text-xs focus:outline-none focus:ring-1 focus:ring-rose-400"
            autoFocus
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={cancelDown}
              className="rounded px-3 py-1 text-xs text-[var(--text-tertiary)] hover:bg-[var(--border)]"
            >
              Annuler
            </button>
            <button
              type="button"
              onClick={submitDownWithComment}
              className="rounded bg-rose-600 px-3 py-1 text-xs text-white hover:bg-rose-700"
            >
              Envoyer
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
