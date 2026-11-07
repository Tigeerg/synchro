import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { conversationsApi, projectsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import { useShell } from '../components/layout/ShellContext'
import { ProjectConversationsSection } from '../components/projects/ProjectConversationsSection'
import { ProjectFilesSection } from '../components/projects/ProjectFilesSection'
import { AddChatsToProjectDialog } from '../components/projects/AddChatsToProjectDialog'
import { ProjectFormDialog } from '../components/projects/ProjectFormDialog'
import { ProjectOverview } from '../components/projects/ProjectOverview'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { EmptyState } from '../components/ui/EmptyState'
import {
  AlertIcon,
  ChevronLeftIcon,
  MenuIcon,
  RefreshIcon,
  TrashIcon,
} from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'
import { EMPTY_FILTERS, useConversations } from '../hooks/useConversations'
import { useProject } from '../hooks/useProject'
import { useWorkspace } from '../workspace/WorkspaceContext'

export function ProjectPage(): JSX.Element {
  const { t } = useTranslation()
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const {
    defaultModel,
    refreshConversations,
    presets,
    agents,
    providerProfiles,
    models,
  } = useWorkspace()
  const { project, loading, error, reload, apply } = useProject(projectId)
  const conversations = useConversations({ ...EMPTY_FILTERS, projectId: projectId ?? '' })
  const [agentKey, setAgentKey] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [editOpen, setEditOpen] = useState(false)
  const [addChatsOpen, setAddChatsOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  useEffect(() => {
    if (project) {
      setAgentKey(project.default_agent_key)
    }
  }, [project])

  async function handleCreateConversation(): Promise<void> {
    if (!project || creating) {
      return
    }
    setCreating(true)
    setCreateError(null)
    try {
      const model = project.provider?.enabled ? project.provider.default_model : defaultModel
      const created = await conversationsApi.create({
        ...(model ? { model } : {}),
        project_id: project.id,
        ...(agentKey ? { agent_key: agentKey } : {}),
      })
      await Promise.allSettled([conversations.refresh(), refreshConversations()])
      setCreating(false)
      navigate(`/c/${created.id}`)
    } catch (caught) {
      setCreateError(toUserMessage(caught))
      setCreating(false)
    }
  }

  async function handleDelete(): Promise<void> {
    if (!project || deleting) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await projectsApi.remove(project.id)
      await refreshConversations()
      setDeleteOpen(false)
      setDeleting(false)
      navigate('/projects', { replace: true })
    } catch (caught) {
      setDeleteError(toUserMessage(caught))
      setDeleteOpen(false)
      setDeleting(false)
    }
  }

  if (loading && !project) {
    return (
      <ProjectFrame>
        <div className="flex flex-1 items-center justify-center gap-3 text-sm text-slate-400">
          <Spinner size="sm" />
          {t('project.loading')}
        </div>
      </ProjectFrame>
    )
  }

  if (!project) {
    return (
      <ProjectFrame>
        <div className="flex flex-1 items-center justify-center">
          <EmptyState
            icon={<AlertIcon className="h-6 w-6" />}
            title={t('project.errorTitle')}
            description={error ?? t('project.notFound')}
            action={
              <div className="flex items-center gap-2">
                <Button variant="secondary" onClick={() => navigate('/projects')}>
                  {t('project.back')}
                </Button>
                <Button variant="primary" onClick={() => void reload()} icon={<RefreshIcon />}>
                  {t('common.retry')}
                </Button>
              </div>
            }
          />
        </div>
      </ProjectFrame>
    )
  }

  return (
    <ProjectFrame>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl space-y-5 px-3 py-5 sm:px-6 sm:py-8">
          {deleteError ? (
            <p
              role="alert"
              className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              {deleteError}
            </p>
          ) : null}

          <ProjectOverview project={project} onEdit={() => setEditOpen(true)} />

          <ProjectConversationsSection
            project={project}
            conversations={conversations}
            agentKey={agentKey}
            creating={creating}
            createError={createError}
            onAgentKeyChange={setAgentKey}
            onCreate={() => void handleCreateConversation()}
            onAddExisting={() => setAddChatsOpen(true)}
          />

          <ProjectFilesSection projectId={project.id} />

          <section className="mt-8 flex flex-col gap-3 border-t border-white/[0.14] pt-5 sm:flex-row sm:items-center sm:justify-between">
            <p className="max-w-xl text-xs leading-5 text-slate-400">{t('project.deleteHint')}</p>
            <Button
              variant="danger"
              size="sm"
              onClick={() => setDeleteOpen(true)}
              icon={<TrashIcon className="h-4 w-4" />}
            >
              {t('project.delete')}
            </Button>
          </section>
        </div>
      </div>

      <ProjectFormDialog
        open={editOpen}
        presets={presets}
        agents={agents}
        providerProfiles={providerProfiles}
        models={models}
        project={project}
        onClose={() => setEditOpen(false)}
        onSaved={(saved) => {
          apply(saved)
          void conversations.refresh()
          void refreshConversations()
        }}
      />

      <AddChatsToProjectDialog
        open={addChatsOpen}
        project={project}
        onClose={() => setAddChatsOpen(false)}
        onAdded={() => {
          void Promise.allSettled([
            conversations.refresh(),
            refreshConversations(),
            reload(),
          ])
        }}
      />

      <ConfirmDialog
        open={deleteOpen}
        title={t('project.deleteTitle')}
        description={t('project.deleteDescription', { name: project.name })}
        confirmLabel={t('project.deleteConfirm')}
        loading={deleting}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteOpen(false)}
      />
    </ProjectFrame>
  )
}

function ProjectFrame({ children }: { children: ReactNode }): JSX.Element {
  const { t } = useTranslation()
  const { openSidebar } = useShell()

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-white/[0.14] px-3 py-2.5 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <Link
          to="/projects"
          className="inline-flex h-9 items-center gap-1 rounded-xl px-2 text-sm text-slate-400 transition-colors hover:bg-white/5 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          {t('project.back')}
        </Link>
      </header>
      {children}
    </div>
  )
}
