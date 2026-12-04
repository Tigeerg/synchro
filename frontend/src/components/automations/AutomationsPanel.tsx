import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ScheduledPrompt } from '../../api/types'
import { automationsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, ClockIcon, PlusIcon, RefreshIcon, TrashIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import {
  automationsUnavailable,
  isAutomationsNotFound,
  markAutomationsUnavailable,
} from './automationAvailability'

interface AutomationsPanelProps {
  /** The chat the scheduled prompts belong to (the answer is written here). */
  conversationId: string
}

type IntervalUnit = 'minutes' | 'hours'

/** `Date` → value accepted by `<input type="datetime-local">` (local wall time). */
function toLocalInputValue(date: Date): string {
  const pad = (value: number): string => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function formatDateTime(iso: string | null): string {
  if (!iso) {
    return ''
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return iso
  }
  return date.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

/**
 * List + create form for scheduled prompts (Stage 7). Self-gating: when the
 * server answers `404` (the feature is off) it renders nothing and remembers it
 * for the session, so no entry point is shown and no error is surfaced.
 */
export function AutomationsPanel({ conversationId }: AutomationsPanelProps): JSX.Element | null {
  const { t } = useTranslation()
  const [items, setItems] = useState<ScheduledPrompt[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [hidden, setHidden] = useState(() => automationsUnavailable())
  const [formOpen, setFormOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ScheduledPrompt | null>(null)
  const [deleting, setDeleting] = useState(false)

  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [runAt, setRunAt] = useState(() => toLocalInputValue(new Date(Date.now() + 60 * 60 * 1000)))
  const [repeat, setRepeat] = useState(false)
  const [intervalValue, setIntervalValue] = useState(1)
  const [intervalUnit, setIntervalUnit] = useState<IntervalUnit>('hours')

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      try {
        const data = await automationsApi.listForConversation(conversationId, signal)
        setItems(data)
        setError(null)
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        if (isAutomationsNotFound(caught)) {
          markAutomationsUnavailable()
          setHidden(true)
          return
        }
        setError(toUserMessage(caught))
      } finally {
        setLoading(false)
      }
    },
    [conversationId],
  )

  useEffect(() => {
    if (hidden) {
      setLoading(false)
      return
    }
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [hidden, load])

  function resetForm(): void {
    setTitle('')
    setContent('')
    setRunAt(toLocalInputValue(new Date(Date.now() + 60 * 60 * 1000)))
    setRepeat(false)
    setIntervalValue(1)
    setIntervalUnit('hours')
  }

  function closeForm(): void {
    resetForm()
    setFormOpen(false)
    setError(null)
  }

  function intervalSeconds(): number | null {
    if (!repeat) {
      return null
    }
    const multiplier = intervalUnit === 'hours' ? 3600 : 60
    return Math.round(intervalValue * multiplier)
  }

  function intervalLabel(item: ScheduledPrompt): string | null {
    const seconds = item.interval_seconds
    if (!seconds) {
      return null
    }
    if (seconds % 3600 === 0) {
      return t('automations.every', {
        count: seconds / 3600,
        unit: t('automations.intervalUnit.hours'),
      })
    }
    return t('automations.every', {
      count: Math.round(seconds / 60),
      unit: t('automations.intervalUnit.minutes'),
    })
  }

  async function handleCreate(): Promise<void> {
    const seconds = intervalSeconds()
    const runDate = new Date(runAt)
    if (
      !title.trim() ||
      !content.trim() ||
      !runAt ||
      Number.isNaN(runDate.getTime()) ||
      (repeat && (seconds === null || seconds < 60))
    ) {
      setError(t('automations.invalid'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      const created = await automationsApi.create(conversationId, {
        title: title.trim(),
        content: content.trim(),
        run_at: runDate.toISOString(),
        interval_seconds: seconds,
      })
      setItems((current) => [...current, created])
      resetForm()
      setFormOpen(false)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  async function handleToggle(item: ScheduledPrompt): Promise<void> {
    setBusyId(item.id)
    setError(null)
    try {
      const updated = await automationsApi.update(item.id, { enabled: !item.enabled })
      setItems((current) => current.map((row) => (row.id === item.id ? updated : row)))
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setError(null)
    try {
      await automationsApi.remove(deleteTarget.id)
      setItems((current) => current.filter((row) => row.id !== deleteTarget.id))
      setDeleteTarget(null)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  if (hidden) {
    return null
  }

  if (loading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner size="sm" label={t('automations.loading')} />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          icon={<PlusIcon className="h-4 w-4" />}
          onClick={() => (formOpen ? closeForm() : setFormOpen(true))}
          aria-expanded={formOpen}
        >
          {t('automations.add')}
        </Button>
        <Button
          variant="ghost"
          size="sm"
          icon={<RefreshIcon className="h-4 w-4" />}
          onClick={() => {
            setLoading(true)
            void load()
          }}
          aria-label={t('common.retry')}
        >
          {t('common.retry')}
        </Button>
      </div>

      {formOpen ? (
        <form
          className="space-y-3 rounded-xl border border-line bg-surface/60 p-3"
          onSubmit={(event) => {
            event.preventDefault()
            void handleCreate()
          }}
        >
          <div className="space-y-1">
            <label htmlFor="automation-title" className="text-xs font-medium text-content-muted">
              {t('automations.newTitle')}
            </label>
            <input
              id="automation-title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={t('automations.newTitlePlaceholder')}
              maxLength={200}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="automation-content" className="text-xs font-medium text-content-muted">
              {t('automations.newContent')}
            </label>
            <textarea
              id="automation-content"
              value={content}
              onChange={(event) => setContent(event.target.value)}
              placeholder={t('automations.newContentPlaceholder')}
              rows={3}
              maxLength={20000}
              className="w-full resize-y rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="automation-run-at" className="text-xs font-medium text-content-muted">
              {t('automations.runAt')}
            </label>
            <input
              id="automation-run-at"
              type="datetime-local"
              value={runAt}
              onChange={(event) => setRunAt(event.target.value)}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>

          <div className="space-y-2">
            <label className="inline-flex items-center gap-2 text-sm text-content">
              <input
                type="checkbox"
                className="h-4 w-4 accent-accent"
                checked={repeat}
                onChange={(event) => setRepeat(event.target.checked)}
              />
              {t('automations.repeat')}
            </label>
            {repeat ? (
              <div className="flex items-center gap-2">
                <label htmlFor="automation-interval" className="text-xs text-content-muted">
                  {t('automations.interval')}
                </label>
                <input
                  id="automation-interval"
                  type="number"
                  min={1}
                  value={intervalValue}
                  onChange={(event) => setIntervalValue(Number(event.target.value))}
                  className="w-20 rounded-lg border border-line bg-surface/80 px-2 py-1 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                />
                <select
                  value={intervalUnit}
                  onChange={(event) => setIntervalUnit(event.target.value as IntervalUnit)}
                  aria-label={t('automations.interval')}
                  className="rounded-lg border border-line bg-surface/80 px-2 py-1 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                >
                  <option value="minutes">{t('automations.intervalUnit.minutes')}</option>
                  <option value="hours">{t('automations.intervalUnit.hours')}</option>
                </select>
              </div>
            ) : null}
          </div>

          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={closeForm} disabled={saving}>
              {t('common.cancel')}
            </Button>
            <Button variant="primary" size="sm" type="submit" loading={saving}>
              {t('common.save')}
            </Button>
          </div>
        </form>
      ) : null}

      {items.length === 0 ? (
        <EmptyState
          compact
          icon={<ClockIcon className="h-5 w-5" />}
          title={t('automations.empty')}
          description={t('automations.emptyHint')}
        />
      ) : (
        <ul className="space-y-2">
          {items.map((item) => {
            const repeatLabel = intervalLabel(item)
            return (
              <li
                key={item.id}
                className="flex items-start gap-3 rounded-xl border border-line bg-surface/60 px-3 py-2.5"
              >
                <div className="min-w-0 flex-1">
                  <p className="break-words text-sm font-medium text-content">{item.title}</p>
                  <p className="mt-0.5 line-clamp-2 break-words text-xs text-content-muted">
                    {item.content}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
                    <span className="inline-flex items-center gap-1">
                      <ClockIcon className="h-3.5 w-3.5" />
                      {t('automations.nextRun', { when: formatDateTime(item.next_run_at) })}
                    </span>
                    {repeatLabel ? (
                      <span className="rounded-full bg-elevated/[0.08] px-2 py-0.5">
                        {repeatLabel}
                      </span>
                    ) : (
                      <span className="rounded-full bg-elevated/[0.08] px-2 py-0.5">
                        {t('automations.once')}
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <label
                    className="inline-flex cursor-pointer items-center gap-1.5"
                    title={t('automations.enabledToggle')}
                  >
                    <input
                      type="checkbox"
                      role="switch"
                      className="h-4 w-4 accent-accent"
                      checked={item.enabled}
                      disabled={busyId === item.id}
                      onChange={() => void handleToggle(item)}
                      aria-label={t('automations.enabledToggle')}
                    />
                    <span className="text-[11px] text-content-muted">
                      {item.enabled ? t('automations.enabledLabel') : t('automations.disabledLabel')}
                    </span>
                  </label>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(item)}
                    aria-label={t('common.delete')}
                    title={t('common.delete')}
                    className={cn(
                      'inline-flex h-7 w-7 items-center justify-center rounded-md text-content-muted transition-colors',
                      'hover:bg-elevated/[0.1] hover:text-rose-400 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent',
                    )}
                  >
                    <TrashIcon className="h-4 w-4" />
                  </button>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        title={t('automations.deleteTitle')}
        description={t('automations.deleteDescription', { name: deleteTarget?.title ?? '' })}
        loading={deleting}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}
