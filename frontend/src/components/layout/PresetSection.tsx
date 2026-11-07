import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Preset } from '../../api/types'
import { cn } from '../../lib/cn'
import {
  presetSectionStorageKey,
  readPresetSectionOpen,
  writePresetSectionOpen,
} from '../../lib/presetSidebar'
import { ChevronDownIcon, SparklesIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface PresetSectionProps {
  presets: Preset[]
  loading: boolean
  creatingKey: string | null
  onStart: (presetKey: string) => void
  userId: string | null
}

const DEFAULT_OPEN = true

/**
 * Collapsible preset picker parked right under the main actions so its options
 * are visible at a glance. Its open/closed state is remembered per user (and
 * defaults to open) and the rows are kept compact to save sidebar space.
 */
export function PresetSection({
  presets,
  loading,
  creatingKey,
  onStart,
  userId,
}: PresetSectionProps): JSX.Element {
  const { t } = useTranslation()
  const storageKey = presetSectionStorageKey(userId)
  const [open, setOpen] = useState(() =>
    readPresetSectionOpen(storageKey, DEFAULT_OPEN),
  )
  const visible = !loading || presets.length > 0

  // Re-read the user's preference when the account changes (login, logout, switch).
  const previousUserRef = useRef(userId)
  useEffect(() => {
    if (previousUserRef.current === userId) {
      return
    }
    previousUserRef.current = userId
    setOpen(readPresetSectionOpen(storageKey, DEFAULT_OPEN))
  }, [storageKey, userId])

  useEffect(() => {
    writePresetSectionOpen(storageKey, open)
  }, [open, storageKey])

  if (!visible) {
    return <div role="presentation" />
  }

  return (
    <section aria-labelledby="preset-section-heading" className="pb-1">
      <button
        id="preset-section-heading"
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full items-center gap-1 rounded-lg px-2 py-1.5 text-left text-[11px] font-medium uppercase tracking-[0.16em] text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <ChevronDownIcon
          className={cn('h-3.5 w-3.5 shrink-0 transition-transform', open && 'rotate-180')}
        />
        <span className="min-w-0 flex-1 truncate">{t('sidebar.presetsHeading')}</span>
      </button>

      {open ? (
        <div className="mt-1 max-h-36 space-y-0.5 overflow-y-auto pl-3 pr-1">
          {loading && presets.length === 0 ? (
            <div className="flex justify-center py-1" aria-hidden="true">
              <Spinner size="sm" />
            </div>
          ) : (
            presets.map((preset) => {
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
                    'flex w-full items-center gap-1.5 rounded-lg border px-2 py-1 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed',
                    busy
                      ? 'border-accent/45 bg-accent/[0.14] text-accent-soft'
                      : 'border-transparent text-content-muted hover:border-line hover:bg-elevated/[0.07] hover:text-content',
                    disabled && !busy && 'opacity-50',
                  )}
                >
                  {busy ? (
                    <Spinner size="sm" />
                  ) : (
                    <SparklesIcon className="h-3.5 w-3.5 shrink-0" />
                  )}
                  <span className="min-w-0 flex-1 truncate">{preset.name}</span>
                </button>
              )
            })
          )}
        </div>
      ) : null}
    </section>
  )
}