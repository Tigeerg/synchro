import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { conversationsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Agent, Conversation, Project } from '../../api/types'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface ProjectPickerDialogProps {
  open: boolean
  conversation: Conversation
  projects: Project[]
  agents: Agent[]
  onClose: () => void
  onSaved: (conversation: Conversation) => void
}

export function ProjectPickerDialog({
  open,
  conversation,
  projects,
  agents,
  onClose,
  onSaved,
}: ProjectPickerDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [projectId, setProjectId] = useState('')
  const [agentKey, setAgentKey] = useState('')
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
    setAgentKey(conversation.agent_key ?? '')
    setSubmitting(false)
    setError(null)
  }, [conversation.agent_key, conversation.project_id, open])

  useEffect(() => {
    if (!selected) {
      setAgentKey('')
      return
    }
    setAgentKey((current) =>
      selected.agent_keys.includes(current) ? current : selected.default_agent_key,
    )
  }, [selected])

  async function handleSubmit(): Promise<void> {
    if (submitting) {
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const payload = {
        project_id: projectId || null,
        ...(projectId && agentKey ? { agent_key: agentKey } : {}),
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
          <Button variant="primary" onClick={() => void handleSubmit()} loading={submitting}>
            {t('chat.projectSubmit')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {projects.length === 0 ? (
          <p className="rounded-xl border border-white/[0.06] bg-ink-950/40 px-3 py-2.5 text-sm text-slate-400">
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
              <label htmlFor="chat-project-select" className="block text-sm font-medium text-slate-200">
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
            </div>

            {selected ? (
              <div className="space-y-1.5">
                <label
                  htmlFor="chat-project-role"
                  className="block text-sm font-medium text-slate-200"
                >
                  {t('chat.projectRoleLabel')}
                </label>
                <select
                  id="chat-project-role"
                  value={agentKey}
                  onChange={(event) => setAgentKey(event.target.value)}
                  className={controlClassName}
                  disabled={submitting}
                >
                  {selected.agent_keys.map((key) => (
                    <option key={key} value={key}>
                      {agents.find((agent) => agent.key === key)?.name ?? key}
                    </option>
                  ))}
                </select>
                <p className="text-xs leading-5 text-slate-500">{t('chat.projectRoleHint')}</p>
              </div>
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
