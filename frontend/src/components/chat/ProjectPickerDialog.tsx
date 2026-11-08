import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { conversationsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Conversation, Project } from '../../api/types'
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
  }, [conversation.project_id, open])

  async function handleSubmit(): Promise<void> {
    if (submitting) {
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const updated = await conversationsApi.update(conversation.id, {
        project_id: projectId || null,
      })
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
          <Button variant="primary" onClick={() => void handleSubmit()} loading={submitting}>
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