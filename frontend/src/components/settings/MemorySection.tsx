import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { memoriesApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { MemoryItem, MemoryKind } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { BookIcon, TrashIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'

const KINDS: MemoryKind[] = ['fact', 'preference', 'decision']

/**
 * Durable memory editor (2.7.26): manually saved facts/preferences shared across
 * chats; background auto-extraction adds entries too, all deletable here.
 */
export function MemorySection(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<MemoryItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [content, setContent] = useState('')
  const [kind, setKind] = useState<MemoryKind>('fact')
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [removing, setRemoving] = useState<MemoryItem | null>(null)
  const [deleting, setDeleting] = useState(false)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const response = await memoriesApi.list(signal)
      setItems(response.items)
    } catch (caught) {
      if (!isAbortError(caught)) {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  async function handleAdd(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const text = content.trim()
    if (!text || saving) {
      setFormError(t('memory.errorEmpty'))
      return
    }
    setSaving(true)
    setFormError(null)
    setError(null)
    try {
      const created = await memoriesApi.create({ content: text, kind })
      setItems((current) => [created, ...current])
      setContent('')
      setKind('fact')
    } catch (caught) {
      setFormError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(): Promise<void> {
    if (!removing || deleting) {
      return
    }
    setDeleting(true)
    setError(null)
    try {
      await memoriesApi.remove(removing.id)
      setItems((current) => current.filter((item) => item.id !== removing.id))
      setRemoving(null)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <section
      aria-labelledby="memory-title"
      aria-busy={loading || saving || deleting || undefined}
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-start gap-2">
        <BookIcon className="mt-0.5 h-4 w-4 shrink-0 text-accent-soft" />
        <div>
          <h2 id="memory-title" className="text-sm font-semibold text-content">
            {t('memory.title')}
          </h2>
          <p className="mt-1 text-xs leading-5 text-content-muted">
            {t('memory.description')}
          </p>
        </div>
      </div>

      <form
        className="mt-4 space-y-3 rounded-xl border border-line bg-surface/40 p-3"
        onSubmit={(event) => void handleAdd(event)}
      >
        <Input
          label={t('memory.contentLabel')}
          value={content}
          onChange={(event) => {
            setContent(event.target.value)
            setFormError(null)
          }}
          placeholder={t('memory.contentPlaceholder')}
          maxLength={500}
          autoComplete="off"
        />
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <label
              htmlFor="memory-kind"
              className="block text-sm font-medium text-content"
            >
              {t('memory.kindLabel')}
            </label>
            <select
              id="memory-kind"
              value={kind}
              onChange={(event) => setKind(event.target.value as MemoryKind)}
              className={controlClassName}
            >
              {KINDS.map((option) => (
                <option key={option} value={option}>
                  {t(`memory.kind.${option}`)}
                </option>
              ))}
            </select>
          </div>
          <Button
            type="submit"
            variant="secondary"
            size="sm"
            loading={saving}
            disabled={saving}
            className="ml-auto"
          >
            {t('memory.add')}
          </Button>
        </div>
        {formError ? (
          <p role="alert" className="text-sm text-red-300">
            {formError}
          </p>
        ) : null}
      </form>

      {error ? (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {error}
        </p>
      ) : null}

      <div className="mt-4">
        {loading && items.length === 0 ? (
          <div className="flex justify-center py-5">
            <Spinner size="sm" label={t('memory.loading')} />
          </div>
        ) : items.length === 0 ? (
          <p className="rounded-xl border border-dashed border-line px-3 py-4 text-sm text-content-muted">
            {t('memory.empty')}
          </p>
        ) : (
          <ul className="divide-y divide-line">
            {items.map((item) => (
              <li key={item.id} className="flex items-start gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="text-sm leading-5 text-content">{item.content}</p>
                  <p className="mt-0.5 flex flex-wrap gap-1.5 text-[11px] text-content-muted">
                    <span className="rounded-full border border-line px-2 py-0.5">
                      {t(`memory.kind.${item.kind}`)}
                    </span>
                    <span className="rounded-full border border-line px-2 py-0.5">
                      {item.source === 'auto' ? t('memory.sourceAuto') : t('memory.sourceManual')}
                    </span>
                    {item.project_id ? (
                      <span className="rounded-full border border-line px-2 py-0.5">
                        {t('memory.scopeProject')}
                      </span>
                    ) : null}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  className="shrink-0 text-content-muted hover:text-rose-200"
                  aria-label={t('memory.removeAria', {
                    content: item.content.slice(0, 60),
                  })}
                  onClick={() => setRemoving(item)}
                >
                  <TrashIcon className="h-4 w-4" />
                  {t('memory.remove')}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={removing !== null}
        title={t('memory.removeTitle')}
        description={t('memory.removeDescription')}
        confirmLabel={t('memory.remove')}
        loading={deleting}
        onConfirm={() => void handleDelete()}
        onClose={() => {
          if (!deleting) {
            setRemoving(null)
          }
        }}
      />
    </section>
  )
}
