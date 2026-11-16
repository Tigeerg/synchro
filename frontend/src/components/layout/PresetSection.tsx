import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Preset, UserPreset } from '../../api/types'
import { cn } from '../../lib/cn'
import {
  presetSectionStorageKey,
  readPresetSectionOpen,
  writePresetSectionOpen,
} from '../../lib/presetSidebar'
import {
  BookIcon,
  ChevronDownIcon,
  PencilIcon,
  SparklesIcon,
  UserIcon,
} from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface PresetSectionProps {
  presets: Preset[]
  loading: boolean
  creatingKey: string | null
  onStart: (presetKey: string) => void
  userId: string | null
  /** The user's own presets, shown in a separate group under the built-ins. */
  userPresets?: UserPreset[]
  creatingUserPresetKey?: string | null
  onStartUserPreset?: (presetId: string) => void
  onManage?: () => void
  /** Opens the full "preset roles" catalog page (Idea 2.1). */
  onOpenCatalog?: () => void
}

const DEFAULT_OPEN = true

/**
 * Collapsible preset picker parked right under the main actions so its options
 * are visible at a glance. It shows the built-in presets, then the user's own
 * presets (stage 2.3) in their own group, plus a link to manage them. Its
 * open/closed state is remembered per user and defaults to open.
 */
export function PresetSection({
  presets,
  loading,
  creatingKey,
  onStart,
  userId,
  userPresets = [],
  creatingUserPresetKey = null,
  onStartUserPreset,
  onManage,
  onOpenCatalog,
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

  const busyKey = creatingKey ?? creatingUserPresetKey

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
        {onOpenCatalog ? (
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation()
              onOpenCatalog()
            }}
            aria-label={t('sidebar.presetCatalog')}
            title={t('sidebar.presetCatalog')}
            className="rounded-md p-1 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <BookIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {onManage ? (
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation()
              onManage()
            }}
            aria-label={t('sidebar.managePresets')}
            title={t('sidebar.managePresets')}
            className="rounded-md p-1 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <PencilIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </button>

      {open ? (
        <div className="mt-1 max-h-40 space-y-0.5 overflow-y-auto pl-3 pr-1">
          {loading && presets.length === 0 ? (
            <div className="flex justify-center py-1" aria-hidden="true">
              <Spinner size="sm" />
            </div>
          ) : (
            presets.map((preset) => {
              const busy = creatingKey === preset.key
              const disabled = busyKey !== null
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

          {userPresets.length > 0 ? (
            <>
              <p className="px-2 pt-2 text-[10px] font-medium uppercase tracking-[0.14em] text-content-muted/70">
                {t('sidebar.myPresetsHeading')}
              </p>
              {userPresets.map((userPreset) => {
                const busy = creatingUserPresetKey === `user:${userPreset.id}`
                const disabled = busyKey !== null
                return (
                  <button
                    key={userPreset.id}
                    type="button"
                    onClick={() => onStartUserPreset?.(userPreset.id)}
                    disabled={disabled || !onStartUserPreset}
                    aria-busy={busy || undefined}
                    aria-label={t('sidebar.userPresetChatAria', { name: userPreset.name })}
                    title={userPreset.description || userPreset.name}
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
                      <UserIcon className="h-3.5 w-3.5 shrink-0" />
                    )}
                    <span className="min-w-0 flex-1 truncate">{userPreset.name}</span>
                  </button>
                )
              })}
            </>
          ) : null}

          {onManage ? (
            <button
              type="button"
              onClick={onManage}
              className="mt-1 flex w-full items-center gap-1.5 rounded-lg border border-dashed border-line px-2 py-1 text-left text-xs text-content-muted transition-colors hover:border-line hover:bg-elevated/[0.07] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <PencilIcon className="h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 flex-1 truncate">{t('sidebar.managePresets')}</span>
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  )
}