'use client'

import { useState } from 'react'

interface SourcesDrawerProps {
  sources: string[]
}

export default function SourcesDrawer({ sources }: SourcesDrawerProps) {
  const [open, setOpen] = useState(false)

  if (!sources.length) return null

  return (
    <div className="mt-2">
      <button
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1.5 text-xs text-[var(--text-tertiary)] hover:text-[var(--text-secondary)] transition-colors cursor-pointer"
      >
        <svg
          className={`h-3 w-3 transition-transform duration-200 ${
            open ? 'rotate-90' : ''
          }`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={2}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M9 5l7 7-7 7"
          />
        </svg>
        {sources.length} source{sources.length > 1 ? 's' : ''} consultée
        {sources.length > 1 ? 's' : ''}
      </button>

      {open && (
        <ul className="mt-1.5 space-y-1 pl-4 border-l-2 border-[var(--border)]">
          {sources.map((src, i) => (
            <li
              key={i}
              className="text-xs text-[var(--text-secondary)] leading-relaxed"
            >
              {src}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
