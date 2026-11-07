import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { flowApi, projectsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { Project, ProjectDetail, PromoteRequest } from '../../api/types'
import { defaultPromoteAgentKey, isPromoteReady } from '../../lib/flow'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

interface PromoteToProjectDialogProps {
  open: boolean
  conversationId: string
  /** A specific flow message/exchange to move; null means the last exchange. */
  messageId?: string | null
  onClose: () => void
}

export function PromoteToProjectDialog({
  open,
  conversationId,
  messageId,
  onClose,
}: PromoteToProjectDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const navigate = useNavigate()
  const { refreshConversations } = useWorkspace()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectsLoading, setProjectsLoading] = useState(false)
  const [projectsError, setProjectsError] = useState<string | null>(null)
  const [projectId, setProjectId] = useState('')
  const [detail, setDetail] = useState<ProjectDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [agentKey, setAgentKey] = useState('')
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    const controller = new AbortController()
    let active = true
    setProjects([])
    setProjectId('')
    setDetail(null)
    setDetailLoading(false)
    setDetailError(null)
    setAgentKey('')
    setProjectsLoading(true)
    setProjectsError(null)
    setSubmitError(null)
    setSubmitting(false)

    projectsApi
      .list(controller.signal)
      .then((data) => {
        if (!active) {
          return
        }
        setProjects(data.items)
        setProjectId((current) =>
          current && data.items.some((project) => project.id === current)
            ? current
            : (data.items[0]?.id ?? ''),
        )
      })
      .catch((caught: unknown) => {
        if (!isAbortError(caught) && active) {
          setProjectsError(toUserMessage(caught))
        }
      })
      .finally(() => {
        if (active) {
          setProjectsLoading(false)
        }
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [open])

  useEffect(() => {
    if (!open || !projectId) {
      setDetail(null)
      setDetailError(null)
      setAgentKey('')
      return
    }
    const controller = new AbortController()
    let active = true
    setDetail(null)
    setAgentKey('')
    setDetailLoading(true)
    setDetailError(null)

    projectsApi
      .get(projectId, controller.signal)
      .then((data) => {
        if (!active) {
          return
        }
        setDetail(data)
        setAgentKey(defaultPromoteAgentKey(data))
      })
      .catch((caught: unknown) => {
        if (!isAbortError(caught) && active) {
          setDetailError(toUserMessage(caught))
        }
      })
      .finally(() => {
        if (active) {
          setDetailLoading(false)
        }
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [open, projectId])

  const canSubmit =
    !submitting && Boolean(projectId) && Boolean(detail) && isPromoteReady(projectId, agentKey)

  async function handleSubmit(): Promise<void> {
    if (!canSubmit) {
      return
    }
    setSubmitting(true)
    setSubmitError(null)
    try {
      const base: PromoteRequest = agentKey
        ? { project_id: projectId, agent_key: agentKey }
        : { project_id: projectId }
      const payload = messageId ? { ...base, message_id: messageId } : base
      const created = await flowApi.promote(conversationId, payload)
      await refreshConversations()
      onClose()
      navigate(`/c/${created.id}`)
    } catch (caught) {
      setSubmitError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  const emptyProjects = !projectsLoading && !projectsError && projects.length === 0

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) {
          onClose()
        }
      }}
      title={t('flow.promoteTitle')}
      description={t('flow.promoteDescription')}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </Button>
          <Button
            variant="primary"
            onClick={() => void handleSubmit()}
            loading={submitting}
            disabled={!canSubmit}
          >
            {t('flow.promoteSubmit')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm leading-6 text-content-muted">{t('flow.promoteHint')}</p>

        {projectsLoading ? (
          <div className="flex items-center gap-2 py-2 text-sm text-content-muted">
            <Spinner size="sm" />
            {t('flow.promoteLoadingProjects')}
          </div>
        ) : null}

        {projectsError ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            {projectsError}
          </p>
        ) : null}

        {emptyProjects ? (
          <div className="space-y-3 rounded-xl border border-line bg-elevated/[0.05] px-4 py-5 text-center">
            <p className="text-sm font-medium text-content">{t('flow.promoteEmptyTitle')}</p>
            <p className="text-sm leading-6 text-content-muted">{t('flow.promoteEmpty')}</p>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                onClose()
                navigate('/projects')
              }}
            >
              {t('flow.promoteGoToProjects')}
            </Button>
          </div>
        ) : null}

        {!projectsLoading && projects.length > 0 ? (
          <div className="space-y-1.5">
            <label
              htmlFor={`${formId}-project`}
              className="block text-sm font-medium text-content"
            >
              {t('flow.promoteProjectLabel')}
            </label>
            <select
              id={`${formId}-project`}
              value={projectId}
              onChange={(event) => setProjectId(event.target.value)}
              className={cn(controlClassName, 'h-11 py-0')}
              disabled={submitting || projectsError !== null}
            >
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {projectId && !emptyProjects ? (
          <div className="space-y-1.5">
            <label htmlFor={`${formId}-role`} className="block text-sm font-medium text-content">
              {t('flow.promoteRoleLabel')}
            </label>
            {detailLoading ? (
              <div className="flex h-11 items-center gap-2 text-sm text-content-muted">
                <Spinner size="sm" />
                {t('common.loading')}
              </div>
            ) : (
              <select
                id={`${formId}-role`}
                value={agentKey}
                onChange={(event) => setAgentKey(event.target.value)}
                className={cn(controlClassName, 'h-11 py-0')}
                disabled={submitting || !detail || detail.agents.length === 0}
              >
                {(detail?.agents ?? []).map((agent) => (
                  <option key={agent.key} value={agent.key}>
                    {agent.name}
                  </option>
                ))}
              </select>
            )}
            {detailError ? (
              <p role="alert" className="text-sm text-red-300">
                {detailError}
              </p>
            ) : detail && detail.agents.length === 0 ? (
              <p className="text-xs text-amber-200">{t('flow.promoteNoRoles')}</p>
            ) : (
              <p className="text-xs text-content-muted">{t('flow.promoteRoleHint')}</p>
            )}
          </div>
        ) : null}

        {submitError ? (
          <p
            role="alert"
            className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
