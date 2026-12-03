import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { attachmentsApi, conversationsApi, workspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  AttachmentRead,
  ChatFilesStrategy,
  Conversation,
  Project,
  UpdateConversationRequest,
} from '../../api/types'
import { MoveFilesOptions } from '../projects/MoveFilesOptions'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface ProjectPickerDialogProps {
  open: boolean
  conversation: Conversation
  projects: Project[]
  onClose: () => void
  onSaved: (conversation: Conversation) => void
}

export function ProjectPickerDialog({
  open,
  conversation,
  projects,
  onClose,
  onSaved,
}: ProjectPickerDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [projectId, setProjectId] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [checkError, setCheckError] = useState<string | null>(null)
  const [files, setFiles] = useState<AttachmentRead[]>([])
  const [folders, setFolders] = useState<string[]>([])
  const [projectHasFiles, setProjectHasFiles] = useState(false)
  const [strategy, setStrategy] = useState<ChatFilesStrategy | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})

  const selected = useMemo(
    () => projects.find((project) => project.id === projectId) ?? null,
    [projectId, projects],
  )

  useEffect(() => {
    if (!open) {
      return
    }
    setProjectId(conversation.project_id ?? '')
    setSubmitting(false)
    setError(null)
    setStrategy(null)
    setMapping({})
  }, [conversation.project_id, open])

  // Only a projectless chat merges its files into the project on move; ask how
  // to handle them when the target project already has files or folders.
  useEffect(() => {
    if (!open || !projectId || conversation.project_id !== null) {
      setFiles([])
      setFolders([])
      setProjectHasFiles(false)
      setChecking(false)
      setCheckError(null)
      return
    }
    const controller = new AbortController()
    let active = true
    setChecking(true)
    setCheckError(null)
    Promise.all([
      workspaceApi.list(projectId, controller.signal),
      attachmentsApi.list(conversation.id, controller.signal),
    ])
      .then(([workspace, attachments]) => {
        if (!active) {
          return
        }
        const nextFolders = workspace.folders ?? []
        setFolders(nextFolders)
        setProjectHasFiles(workspace.total > 0 || nextFolders.length > 0)
        setFiles(attachments.items)
        setMapping(
          Object.fromEntries(attachments.items.map((item) => [item.path, ''])),
        )
        setStrategy(null)
      })
      .catch((caught: unknown) => {
        if (active && !controller.signal.aborted) {
          setCheckError(toUserMessage(caught))
          setFiles([])
          setFolders([])
          setProjectHasFiles(false)
        }
      })
      .finally(() => {
        if (active) {
          setChecking(false)
        }
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [open, projectId, conversation.id, conversation.project_id])

  const needsChoice =
    conversation.project_id === null &&
    projectId !== '' &&
    projectHasFiles &&
    files.length > 0
  const sortAllowed = folders.length > 0

  async function handleSubmit(): Promise<void> {
    if (submitting || checking) {
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const payload: UpdateConversationRequest = {
        project_id: projectId || null,
      }
      if (needsChoice) {
        const nextStrategy: ChatFilesStrategy =
          strategy === null
            ? 'root'
            : strategy === 'sort' && !sortAllowed
              ? 'root'
              : strategy
        payload.chat_files = nextStrategy
        if (nextStrategy === 'sort') {
          payload.chat_file_map = Object.fromEntries(
            files.map((file) => [file.path, mapping[file.path] ?? '']),
          )
        }
      }
      const updated = await conversationsApi.update(conversation.id, payload)
      onSaved(updated)
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) {
          onClose()
        }
      }}
      title={t('chat.projectDialogTitle')}
      description={t('chat.projectDialogDescription')}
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
              checking ||
              checkError !== null ||
              (needsChoice && strategy === null)
            }
          >
            {t('chat.projectSubmit')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {projects.length === 0 ? (
          <p className="rounded-xl border border-line bg-app/40 px-3 py-2.5 text-sm text-content-muted">
            {t('chat.projectEmpty')}{' '}
            <Link
              to="/projects"
              className="text-accent-soft underline-offset-4 hover:underline"
              onClick={onClose}
            >
              {t('chat.projectCreateLink')}
            </Link>
          </p>
        ) : (
          <>
            <div className="space-y-1.5">
              <label htmlFor="chat-project-select" className="block text-sm font-medium text-content">
                {t('chat.projectLabel')}
              </label>
              <select
                id="chat-project-select"
                value={projectId}
                onChange={(event) => setProjectId(event.target.value)}
                className={controlClassName}
                disabled={submitting}
              >
                <option value="">{t('chat.projectNone')}</option>
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
              {selected ? (
                <p className="text-xs leading-5 text-content-muted">{t('chat.projectPickHint')}</p>
              ) : null}
            </div>

            {checking ? (
              <p className="text-xs text-content-muted">{t('project.moveFilesChecking')}</p>
            ) : null}
            {checkError ? (
              <p role="alert" className="text-sm text-red-200">
                {checkError}
              </p>
            ) : null}
            {needsChoice && !checking && !checkError ? (
              <MoveFilesOptions
                strategy={strategy}
                onStrategyChange={setStrategy}
                files={files}
                folders={folders}
                mapping={mapping}
                onMappingChange={setMapping}
                disabled={submitting}
              />
            ) : null}
          </>
        )}

        {error ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
