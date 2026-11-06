import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { conversationsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Conversation, Project } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

interface AddChatsToProjectDialogProps {
  open: boolean
  project: Project
  onClose: () => void
  onAdded: () => void
}

export function AddChatsToProjectDialog({
  open,
  project,
  onClose,
  onAdded,
}: AddChatsToProjectDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [chats, setChats] = useState<Conversation[]>([])
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [filter, setFilter] = useState('')
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    const controller = new AbortController()
    let active = true
    setLoading(true)
    setLoadError(null)
    setSubmitError(null)
    setSelected(new Set())
    setFilter('')
    setLoaded(false)
    conversationsApi
      .list({ limit: 100 }, controller.signal)
      .then((data) => {
        if (!active) {
          return
        }
        setChats(data.items.filter((chat) => chat.project_id !== project.id && chat.mode !== 'flow'))
        setLoaded(true)
      })
      .catch((caught: unknown) => {
        if (active) {
          setLoadError(toUserMessage(caught))
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false)
        }
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [open, project.id])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    if (!needle) {
      return chats
    }
    return chats.filter((chat) => chat.title.toLowerCase().includes(needle))
  }, [chats, filter])

  function toggle(id: string): void {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }

  async function handleSubmit(): Promise<void> {
    if (selected.size === 0 || submitting) {
      return
    }
    setSubmitting(true)
    setSubmitError(null)
    const results = await Promise.allSettled(
      Array.from(selected).map((id) =>
        conversationsApi.update(id, { project_id: project.id }),
      ),
    )
    const failed = results.filter((result) => result.status === 'rejected').length
    setSubmitting(false)
    if (failed > 0) {
      setSubmitError(t('project.addChatsError', { count: failed }))
      return
    }
    onAdded()
    onClose()
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) {
          onClose()
        }
      }}
      title={t('project.addChatsTitle')}
      description={t('project.addChatsDescription', { name: project.name })}
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </Button>
          <Button
            variant="primary"
            onClick={() => void handleSubmit()}
            loading={submitting}
            disabled={selected.size === 0}
          >
            {t('project.addChatsSubmit', { count: selected.size })}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <input
          type="search"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder={t('project.addChatsSearch')}
          aria-label={t('project.addChatsSearch')}
          className={controlClassName}
        />

        {loading ? (
          <div className="flex justify-center py-8">
            <Spinner size="sm" label={t('common.loading')} />
          </div>
        ) : loadError ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{loadError}</span>
          </p>
        ) : loaded && filtered.length === 0 ? (
          <p className="rounded-xl border border-white/[0.06] bg-ink-950/40 px-3 py-2.5 text-sm text-slate-400">
            {chats.length === 0 ? t('project.addChatsNone') : t('project.addChatsEmpty')}
          </p>
        ) : (
          <div className="max-h-80 overflow-y-auto rounded-xl border border-white/[0.06] bg-ink-900/50">
            {filtered.map((chat) => (
              <label
                key={chat.id}
                className="flex cursor-pointer items-start gap-2.5 border-b border-white/[0.04] px-3 py-2.5 last:border-b-0 hover:bg-white/[0.03]"
              >
                <input
                  type="checkbox"
                  checked={selected.has(chat.id)}
                  onChange={() => toggle(chat.id)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-white/20 bg-ink-900 accent-cyan-400"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-slate-200">{chat.title}</span>
                  <span className="mt-0.5 block text-[11px] text-slate-500">
                    {chat.project_name
                      ? t('project.addChatsFrom', { name: chat.project_name })
                      : t('project.addChatsStandalone')}
                    {' · '}
                    {formatDateTime(chat.updated_at)}
                  </span>
                </span>
              </label>
            ))}
          </div>
        )}

        {submitError ? (
          <p role="alert" className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
