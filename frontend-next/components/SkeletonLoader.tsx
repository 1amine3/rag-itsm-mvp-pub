'use client'

export default function SkeletonLoader() {
  return (
    <div className="flex gap-3 max-w-[520px]" aria-label="Chargement...">
      {/* Avatar placeholder */}
      <div className="h-7 w-7 rounded-full bg-[var(--border-light)] flex-shrink-0 mt-0.5" />

      {/* Content lines */}
      <div className="flex-1 space-y-2.5 pt-1">
        <div className="skeleton-line w-[85%]" />
        <div className="skeleton-line w-[65%]" />
        <div className="skeleton-line w-[45%]" />
      </div>
    </div>
  )
}
