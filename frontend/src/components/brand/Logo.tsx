import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'

export function LogoMark({ className }: { className?: string }): JSX.Element {
  const gradientId = `synchro-mark-${useId().replace(/:/g, '')}`
  return (
    <svg
      viewBox="0 0 64 64"
      className={cn('h-9 w-9', className)}
      role="img"
      aria-label="Synchro"
    >
      <defs>
        <linearGradient id={gradientId} x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
          <stop stopColor="#22d3ee" />
          <stop offset="1" stopColor="#34d399" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="15" fill="#0a1218" />
      <rect width="64" height="64" rx="15" fill="none" stroke="rgba(255,255,255,0.08)" />
      <path
        d="M20 25a14 14 0 0 1 23-6"
        fill="none"
        stroke={`url(#${gradientId})`}
        strokeWidth="6"
        strokeLinecap="round"
      />
      <path
        d="M44 39a14 14 0 0 1-23 6"
        fill="none"
        stroke={`url(#${gradientId})`}
        strokeWidth="6"
        strokeLinecap="round"
      />
      <circle cx="32" cy="32" r="3.5" fill="#67e8f9" />
    </svg>
  )
}

export function Logo({
  compact = false,
  className,
}: {
  compact?: boolean
  className?: string
}): JSX.Element {
  const { t } = useTranslation()

  return (
    <span className={cn('inline-flex items-center gap-2.5', className)}>
      <LogoMark className={compact ? 'h-8 w-8' : 'h-10 w-10'} />
      <span className="flex flex-col leading-none">
        <span className="bg-gradient-to-r from-accent-soft to-mint bg-clip-text text-lg font-semibold tracking-tight text-transparent">
          Synchro
        </span>
        {!compact ? (
          <span className="mt-1 text-[10px] uppercase tracking-[0.2em] text-content-muted">
            {t('brand.tagline')}
          </span>
        ) : null}
      </span>
    </span>
  )
}
