import { useTranslation } from 'react-i18next'
import type { Preset } from '../../api/types'
import { cn } from '../../lib/cn'
import { SparklesIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface PresetStripProps {
  presets: Preset[]
  loading: boolean
  creatingKey: string | null
  onStart: (presetKey: string) => void
}

export function PresetStrip({
  presets,
  loading,
  creatingKey,
  onStart,
}: PresetStripProps): JSX.Element | null {
  const { t } = useTranslation()

  if (!loading && presets.length === 0) {
    return null
  }

  return (
    <section aria-label={t('sidebar.presetsAria')} className="space-y-1">
      <h2 className="px-1 text-[11px] font-medium uppercase tracking-[0.16em] text-slate-500">
        {t('sidebar.presetsHeading')}
      </h2>

      {loading && presets.length === 0 ? (
        <div className="flex gap-1.5 overflow-hidden px-1 py-0.5" aria-hidden="true">
          {Array.from({ length: 4 }, (_, index) => (
            <span
              key={index}
              className="h-8 w-20 shrink-0 animate-pulse rounded-full bg-white/[0.05]"
            />
          ))}
        </div>
      ) : (
        <div className="no-scrollbar -mx-1 flex gap-1.5 overflow-x-auto px-1 py-0.5">
          {presets.map((preset) => {
            const busy = creatingKey === preset.key
            const disabled = creatingKey !== null
            return (
              <button
                key={preset.key}
                type="button"
                onClick={() => onStart(preset.key)}
                disabled={disabled}
                aria-busy={busy || undefined}
                aria-label={t('sidebar.presetChatAria', { name: preset.name })}
                title={preset.description || preset.name}
                className={cn(
                  'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-2.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed',
                  busy
                    ? 'border-accent/45 bg-accent/[0.14] text-accent-soft'
                    : 'border-white/[0.07] bg-white/[0.02] text-slate-300 hover:border-accent/25 hover:bg-accent/[0.06] hover:text-slate-100',
                  disabled && !busy && 'opacity-50',
                )}
              >
                {busy ? (
                  <Spinner size="sm" />
                ) : (
                  <SparklesIcon className="h-3.5 w-3.5 shrink-0" />
                )}
                <span className="max-w-[150px] truncate">{preset.name}</span>
              </button>
            )
          })}
        </div>
      )}
    </section>
  )
}
