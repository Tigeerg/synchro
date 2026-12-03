import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { conversationsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  ChatFilesStrategy,
  Conversation,
  MovePreview,
  Project,
  UpdateConversationRequest,
} from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { MoveFilesOptions } from './MoveFilesOptions'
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
  const [previews, setPreviews] = useState<Record<string, MovePreview | null>>({})
  const [previewing, setPreviewing] = useState(false)
  const [strategy, setStrategy] = useState<ChatFilesStrategy | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})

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
    setPreviews({})
    setPreviewing(false)
    setStrategy(null)
    setMapping({})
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

  const selectedChats = useMemo(
    () => chats.filter((chat) => selected.has(chat.id)),
    [chats, selected],
  )

  // Only a projectless chat merges its files into the target project; ask the
  // server what it would move instead of guessing on the client.
  useEffect(() => {
    if (!open) {
      return
    }
    const missing = selectedChats
      .filter((chat) => chat.project_id === null && !(chat.id in previews))
      .map((chat) => chat.id)
    if (missing.length === 0) {
      setPreviewing(false)
      return
    }
    const controller = new AbortController()
    let active = true
    setPreviewing(true)
    Promise.all(
      missing.map((id) =>
        conversationsApi
          .movePreview(id, project.id, controller.signal)
          .then((preview) => [id, preview] as const)
          .catch(() => [id, null] as const),
      ),
    ).then((entries) => {
      if (!active) {
        return
      }
      setPreviews((current) => {
        const next = { ...current }
        for (const [id, preview] of entries) {
          next[id] = preview
        }
        return next
      })
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [open, previews, project.id, selectedChats])

  const projectlessSelected = selectedChats.filter((chat) => chat.project_id === null)
  const pendingPreviews = projectlessSelected.some((chat) => !(chat.id in previews))
  const failedPreviews = projectlessSelected.some((chat) => previews[chat.id] === null)
  const firstPreview = projectlessSelected
    .map((chat) => previews[chat.id])
    .find((preview): preview is MovePreview => preview != null)
  const projectHasFiles = firstPreview?.project_has_files ?? false
  const folders = firstPreview?.project_folders ?? []
  const conflicting = projectlessSelected.filter(
    (chat) => (previews[chat.id]?.chat_files.length ?? 0) > 0,
  )
  const needsChoice = projectHasFiles && conflicting.length > 0
  const singleChatId = conflicting.length === 1 ? conflicting[0].id : null
  const sortFiles = singleChatId
    ? (previews[singleChatId]?.chat_files ?? []).map((path) => ({
        path,
        name: path.split('/').pop() ?? path,
      }))
    : []
  const allowSort = singleChatId !== null && folders.length > 0

  useEffect(() => {
    if (strategy === 'sort' && !allowSort) {
      setStrategy(null)
    }
  }, [allowSort, strategy])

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
      Array.from(selected).map((id) => {
        const payload: UpdateConversationRequest = { project_id: project.id }
        const preview = previews[id]
        if (needsChoice && preview && preview.chat_files.length > 0) {
          const next: ChatFilesStrategy =
            strategy === 'sort'
              ? allowSort && id === singleChatId
                ? 'sort'
                : 'root'
              : (strategy ?? 'root')
          payload.chat_files = next
          if (next === 'sort') {
            payload.chat_file_map = Object.fromEntries(
              preview.chat_files.map((path) => [path, mapping[path] ?? '']),
            )
          }
        }
        return conversationsApi.update(id, payload)
      }),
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
            disabled={
              selected.size === 0 ||
              previewing ||
              pendingPreviews ||
              failedPreviews ||
              (needsChoice && strategy === null)
            }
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
          <p className="rounded-xl border border-line bg-app/40 px-3 py-2.5 text-sm text-content-muted">
            {chats.length === 0 ? t('project.addChatsNone') : t('project.addChatsEmpty')}
          </p>
        ) : (
          <div className="max-h-80 overflow-y-auto rounded-xl border border-line bg-surface/50">
            {filtered.map((chat) => (
              <label
                key={chat.id}
                className="flex cursor-pointer items-start gap-2.5 border-b border-line px-3 py-2.5 last:border-b-0 hover:bg-elevated/[0.06]"
              >
                <input
                  type="checkbox"
                  checked={selected.has(chat.id)}
                  onChange={() => toggle(chat.id)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-content">{chat.title}</span>
                  <span className="mt-0.5 block text-[11px] text-content-muted">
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

        {previewing || pendingPreviews ? (
          <p className="text-xs text-content-muted">{t('project.moveFilesChecking')}</p>
        ) : null}
        {failedPreviews ? (
          <p role="alert" className="text-sm text-red-200">
            {t('project.moveFilesCheckError')}
          </p>
        ) : null}
        {needsChoice && !pendingPreviews && !failedPreviews ? (
          <MoveFilesOptions
            strategy={strategy}
            onStrategyChange={setStrategy}
            files={sortFiles}
            folders={folders}
            mapping={mapping}
            onMappingChange={setMapping}
            allowSort={allowSort}
            sortHint={allowSort ? undefined : t('project.moveFilesSortUnavailable')}
            disabled={submitting}
          />
        ) : null}

        {submitError ? (
          <p role="alert" className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
