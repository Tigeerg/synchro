import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { attachmentsApi, conversationsApi, workspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  AttachmentRead,
  ChatFilesStrategy,
  Conversation,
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
  const [projectInfo, setProjectInfo] = useState<{ hasFiles: boolean; folders: string[] }>({
    hasFiles: false,
    folders: [],
  })
  const [projectCheckError, setProjectCheckError] = useState<string | null>(null)
  const [attachments, setAttachments] = useState<Record<string, AttachmentRead[] | null>>({})
  const [attachmentsError, setAttachmentsError] = useState<string | null>(null)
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
    setAttachments({})
    setAttachmentsError(null)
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

  // The target project's structure decides whether files need a choice at all.
  useEffect(() => {
    if (!open) {
      return
    }
    const controller = new AbortController()
    let active = true
    setProjectInfo({ hasFiles: false, folders: [] })
    setProjectCheckError(null)
    workspaceApi
      .list(project.id, controller.signal)
      .then((workspace) => {
        if (!active) {
          return
        }
        const folders = workspace.folders ?? []
        setProjectInfo({ hasFiles: workspace.total > 0 || folders.length > 0, folders })
      })
      .catch((caught: unknown) => {
        if (active && !controller.signal.aborted) {
          setProjectCheckError(toUserMessage(caught))
        }
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [open, project.id])

  const selectedChats = useMemo(
    () => chats.filter((chat) => selected.has(chat.id)),
    [chats, selected],
  )

  // Attachments are fetched lazily for the selected projectless chats only:
  // chats from another project keep their files where they are.
  useEffect(() => {
    if (!open) {
      return
    }
    const missing = selectedChats
      .filter((chat) => chat.project_id === null && !(chat.id in attachments))
      .map((chat) => chat.id)
    if (missing.length === 0) {
      return
    }
    const controller = new AbortController()
    let active = true
    Promise.all(
      missing.map((id) =>
        attachmentsApi
          .list(id, controller.signal)
          .then((data) => [id, data.items] as const)
          .catch(() => [id, null] as const),
      ),
    ).then((entries) => {
      if (!active) {
        return
      }
      setAttachments((current) => {
        const next = { ...current }
        for (const [id, items] of entries) {
          next[id] = items
        }
        return next
      })
      setAttachmentsError(
        entries.some(([, items]) => items === null) ? t('project.moveFilesCheckError') : null,
      )
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [attachments, open, selectedChats, t])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    if (!needle) {
      return chats
    }
    return chats.filter((chat) => chat.title.toLowerCase().includes(needle))
  }, [chats, filter])

  const conflicting = useMemo(
    () =>
      selectedChats.filter(
        (chat) => chat.project_id === null && (attachments[chat.id]?.length ?? 0) > 0,
      ),
    [attachments, selectedChats],
  )
  const needsChoice = projectInfo.hasFiles && conflicting.length > 0
  const singleChatId = conflicting.length === 1 ? conflicting[0].id : null
  const sortFiles = singleChatId ? (attachments[singleChatId] ?? []) : []
  const allowSort = singleChatId !== null && projectInfo.folders.length > 0
  const pendingAttachments = selectedChats.some(
    (chat) => chat.project_id === null && !(chat.id in attachments),
  )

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
        const chatFiles = attachments[id]
        if (needsChoice && chatFiles && chatFiles.length > 0) {
          const next: ChatFilesStrategy =
            strategy === 'sort'
              ? allowSort && id === singleChatId
                ? 'sort'
                : 'root'
              : (strategy ?? 'root')
          payload.chat_files = next
          if (next === 'sort') {
            payload.chat_file_map = Object.fromEntries(
              chatFiles.map((file) => [file.path, mapping[file.path] ?? '']),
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
              pendingAttachments ||
              projectCheckError !== null ||
              attachmentsError !== null ||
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

        {pendingAttachments ? (
          <p className="text-xs text-content-muted">{t('project.moveFilesChecking')}</p>
        ) : null}
        {projectCheckError || attachmentsError ? (
          <p role="alert" className="text-sm text-red-200">
            {projectCheckError ?? attachmentsError}
          </p>
        ) : null}
        {needsChoice && !pendingAttachments ? (
          <MoveFilesOptions
            strategy={strategy}
            onStrategyChange={setStrategy}
            files={sortFiles}
            folders={projectInfo.folders}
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
