'use client'

interface StatusIndicatorProps {
  online: boolean
  label: string
  detail?: string
}

export default function StatusIndicator({
  online,
  label,
  detail,
}: StatusIndicatorProps) {
  return (
    <div className="flex items-center gap-2.5">
      <span
        className={`block h-2 w-2 rounded-full flex-shrink-0 ${
          online
            ? 'bg-[var(--success)] pulse-dot'
            : 'bg-[var(--danger)]'
        }`}
      />
      <div className="min-w-0">
        <span className="text-sm text-[var(--text-primary)] font-medium">
          {label}
        </span>
        {detail && (
          <span className="block text-xs text-[var(--text-tertiary)] truncate">
            {detail}
          </span>
        )}
      </div>
    </div>
  )
}
