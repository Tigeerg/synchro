import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { conversationsApi, projectsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import { useShell } from '../components/layout/ShellContext'
import { ProjectConversationsSection } from '../components/projects/ProjectConversationsSection'
import { ProjectFilesManager } from '../components/projects/ProjectFilesManager'
import { AddChatsToProjectDialog } from '../components/projects/AddChatsToProjectDialog'
import { ProjectFormDialog } from '../components/projects/ProjectFormDialog'
import { ProjectOverview } from '../components/projects/ProjectOverview'
import { ProjectMapSection } from '../components/projects/ProjectMapSection'
import { ProjectPermissionsSection } from '../components/projects/ProjectPermissionsSection'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/EmptyState'
import { AlertIcon, ChevronLeftIcon, MenuIcon, RefreshIcon, SettingsIcon } from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'
import { Tabs, tabButtonId, tabPanelId } from '../components/ui/Tabs'
import { EMPTY_FILTERS, useConversations } from '../hooks/useConversations'
import { useProject } from '../hooks/useProject'
import { useWorkspace } from '../workspace/WorkspaceContext'

type ProjectTab = 'overview' | 'files'
const TABS: ProjectTab[] = ['overview', 'files']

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
  const [tab, setTab] = useState<ProjectTab>('overview')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [editOpen, setEditOpen] = useState(false)
  const [addChatsOpen, setAddChatsOpen] = useState(false)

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
      })
      await Promise.allSettled([conversations.refresh(), refreshConversations()])
      setCreating(false)
      navigate(`/c/${created.id}`)
    } catch (caught) {
      setCreateError(toUserMessage(caught))
      setCreating(false)
    }
  }

  async function handleDeleteProject(): Promise<void> {
    if (!project) {
      return
    }
    await projectsApi.remove(project.id)
    await refreshConversations()
    navigate('/projects', { replace: true })
  }

  if (loading && !project) {
    return (
      <ProjectFrame>
        <div className="flex flex-1 items-center justify-center gap-3 text-sm text-content-muted">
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
    <ProjectFrame
      actions={
        <Button
          variant="secondary"
          size="sm"
          icon={<SettingsIcon className="h-4 w-4" />}
          onClick={() => setEditOpen(true)}
        >
          {t('project.settings')}
        </Button>
      }
    >
      <Tabs
        idBase="project"
        label={project.name}
        tabs={TABS.map((id) => ({ id, label: t(`project.tabs.${id}`) }))}
        active={tab}
        onChange={(id) => setTab(id as ProjectTab)}
        className="shrink-0 px-3 sm:px-6"
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {tab === 'overview' ? (
          <div
            id={tabPanelId('project', 'overview')}
            role="tabpanel"
            aria-labelledby={tabButtonId('project', 'overview')}
            className="mx-auto w-full max-w-4xl space-y-5 px-3 py-5 sm:px-6 sm:py-8"
          >
            <ProjectOverview project={project} onEdit={() => setEditOpen(true)} />
            <ProjectMapSection project={project} />
            <ProjectPermissionsSection projectId={project.id} />
            <ProjectConversationsSection
              conversations={conversations}
              creating={creating}
              createError={createError}
              onCreate={() => void handleCreateConversation()}
              onAddExisting={() => setAddChatsOpen(true)}
            />
          </div>
        ) : (
          <div
            id={tabPanelId('project', 'files')}
            role="tabpanel"
            aria-labelledby={tabButtonId('project', 'files')}
            className="flex h-full w-full flex-col px-3 py-4 sm:px-6"
          >
            <ProjectFilesManager projectId={project.id} projectName={project.name} />
          </div>
        )}
      </div>

      <ProjectFormDialog
        open={editOpen}
        presets={presets}
        agents={agents}
        providerProfiles={providerProfiles}
        models={models}
        project={project}
        onDelete={handleDeleteProject}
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
    </ProjectFrame>
  )
}

function ProjectFrame({
  children,
  actions,
}: {
  children: ReactNode
  actions?: ReactNode
}): JSX.Element {
  const { t } = useTranslation()
  const { openSidebar } = useShell()

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-line px-3 py-2.5 sm:px-5">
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
          className="inline-flex h-9 items-center gap-1 rounded-xl px-2 text-sm text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          {t('project.back')}
        </Link>
        <div className="ml-auto flex shrink-0 items-center gap-2">{actions}</div>
      </header>
      {children}
    </div>
  )
}
