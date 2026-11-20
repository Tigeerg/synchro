import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import type { ProjectDetail } from '../api/types'
import { useShell } from '../components/layout/ShellContext'
import { ProjectFormDialog } from '../components/projects/ProjectFormDialog'
import { ProjectCard } from '../components/projects/ProjectCard'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/EmptyState'
import { AlertIcon, FolderPlusIcon, MenuIcon, RefreshIcon } from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'
import { useProjects } from '../hooks/useProjects'
import { useWorkspace } from '../workspace/WorkspaceContext'

export function ProjectsPage(): JSX.Element {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { openSidebar } = useShell()
  const { items, loading, error, refresh } = useProjects()
  const {
    presets,
    agents,
    providerProfiles,
    models,
    catalogLoading,
    catalogError,
    refreshCatalog,
    refreshProjects,
  } = useWorkspace()
  const [createOpen, setCreateOpen] = useState(false)

  const canCreate = !catalogLoading
  const showLoading = loading && items.length === 0

  function handleCreated(project: ProjectDetail): void {
    // Re-issue #8: the sidebar reads its own projects list — refresh it so a new
    // project appears immediately, without a full page reload.
    void refreshProjects()
    void refresh()
    navigate(`/projects/${project.id}`)
  }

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
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold text-content">
          {t('projects.title')}
        </h1>
        <Button
          variant="primary"
          size="sm"
          icon={<FolderPlusIcon className="h-4 w-4" />}
          onClick={() => setCreateOpen(true)}
          disabled={!canCreate}
        >
          {t('projects.newProject')}
        </Button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-5xl px-3 py-5 sm:px-6 sm:py-8">
          <p className="max-w-2xl text-sm leading-6 text-content-muted">{t('projects.description')}</p>

          {catalogError ? (
            <div
              role="alert"
              className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              <span className="min-w-0 flex-1">{t('projects.catalogError')}</span>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void refreshCatalog()}
                icon={<RefreshIcon className="h-4 w-4" />}
              >
                {t('common.retry')}
              </Button>
            </div>
          ) : null}

          <div className="mt-6">
            {showLoading ? (
              <div
                className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
                aria-label={t('projects.loading')}
              >
                {Array.from({ length: 3 }, (_, index) => (
                  <div
                    key={index}
                    className="min-h-40 animate-pulse rounded-2xl border border-line bg-elevated/[0.05] p-5"
                  >
                    <div className="h-4 w-1/2 rounded bg-elevated/10" />
                    <div className="mt-3 h-3 w-3/4 rounded bg-elevated/[0.06]" />
                    <div className="mt-2 h-3 w-2/3 rounded bg-elevated/[0.06]" />
                  </div>
                ))}
              </div>
            ) : error && items.length === 0 ? (
              <EmptyState
                icon={<AlertIcon className="h-6 w-6" />}
                title={t('projects.errorTitle')}
                description={error}
                action={
                  <Button variant="primary" onClick={() => void refresh()} icon={<RefreshIcon />}>
                    {t('common.retry')}
                  </Button>
                }
              />
            ) : items.length === 0 ? (
              <EmptyState
                icon={<FolderPlusIcon className="h-6 w-6" />}
                title={t('projects.emptyTitle')}
                description={t('projects.emptyText')}
                action={
                  canCreate ? (
                    <Button
                      variant="primary"
                      onClick={() => setCreateOpen(true)}
                      icon={<FolderPlusIcon />}
                    >
                      {t('projects.newProject')}
                    </Button>
                  ) : catalogLoading ? (
                    <span className="inline-flex items-center gap-2 text-sm text-content-muted">
                      <Spinner size="sm" />
                      {t('common.loading')}
                    </span>
                  ) : null
                }
              />
            ) : (
              <>
                {error ? (
                  <div
                    role="alert"
                    className="mb-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
                  >
                    {error}
                  </div>
                ) : null}
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {items.map((project) => (
                    <ProjectCard
                      key={project.id}
                      project={project}
                      providerProfiles={providerProfiles}
                    />
                  ))}
                </div>
                {loading ? (
                  <div className="mt-4 flex justify-center">
                    <Spinner size="sm" label={t('projects.loading')} />
                  </div>
                ) : null}
              </>
            )}
          </div>
        </div>
      </div>

      <ProjectFormDialog
        open={createOpen}
        presets={presets}
        agents={agents}
        providerProfiles={providerProfiles}
        models={models}
        onClose={() => setCreateOpen(false)}
        onSaved={handleCreated}
      />
    </div>
  )
}
