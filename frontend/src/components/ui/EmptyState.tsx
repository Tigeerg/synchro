import type { ReactNode } from 'react'

interface EmptyStateProps {
  icon?: ReactNode
  title: string
  description?: string
  action?: ReactNode
  compact?: boolean
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  compact = false,
}: EmptyStateProps): JSX.Element {
  return (
    <div
      className={
        compact
          ? 'flex flex-col items-center px-4 py-8 text-center'
          : 'flex flex-col items-center justify-center px-6 py-16 text-center'
      }
    >
      {icon ? (
        <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-white/10 bg-white/[0.04] text-accent-soft">
          {icon}
        </div>
      ) : null}
      <h3 className={compact ? 'text-sm font-medium text-slate-200' : 'text-lg font-semibold text-slate-100'}>
        {title}
      </h3>
      {description ? (
        <p className="mt-2 max-w-md text-sm leading-6 text-slate-400">{description}</p>
      ) : null}
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  )
}
