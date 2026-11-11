import { useTranslation } from 'react-i18next'

interface ResearchModeToggleProps {
  enabled: boolean
  disabled?: boolean
  onChange: (value: boolean) => void
}

/**
 * A labeled switch for the per-chat «Исследователь» research mode (Step 2.2.3).
 * When enabled the assistant runs multi-step web research (several searches,
 * source comparison, a cited report).
 */
export function ResearchModeToggle({
  enabled,
  disabled = false,
  onChange,
}: ResearchModeToggleProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      aria-label={t('chat.researchModeToggle')}
      disabled={disabled}
      onClick={() => onChange(!enabled)}
      className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
    >
      <span className="min-w-0">
        <span className="block text-sm text-content">{t('chat.researchModeEnabled')}</span>
        <span className="block text-[11px] leading-4 text-content-muted">
          {t('chat.researchModeHint')}
        </span>
      </span>
      <span
        className={
          enabled
            ? 'relative h-6 w-11 shrink-0 rounded-full bg-accent transition-colors'
            : 'relative h-6 w-11 shrink-0 rounded-full bg-elevated/[0.14] transition-colors'
        }
      >
        <span
          className={
            enabled
              ? 'absolute left-6 top-1 h-4 w-4 rounded-full bg-white transition-all'
              : 'absolute left-1 top-1 h-4 w-4 rounded-full bg-white transition-all'
          }
        />
      </span>
    </button>
  )
}
