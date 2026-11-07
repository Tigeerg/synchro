import { useTranslation } from 'react-i18next'

interface AutoscrollToggleProps {
  enabled: boolean
  onChange: (value: boolean) => void
}

/** A labeled switch for the per-user autoscroll preference in the settings. */
export function AutoscrollToggle({ enabled, onChange }: AutoscrollToggleProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      aria-label={t('chat.autoScrollEnabled')}
      onClick={() => onChange(!enabled)}
      className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <span className="text-sm text-content-muted">{t('chat.autoScrollHint')}</span>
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