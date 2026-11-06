import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { Project } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { FilterIcon, SettingsIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ProjectFilterListProps {
  projects: Project[]
  loading: boolean
  error: string | null
  activeProjectId: string
  onSelect: (projectId: string) => void
  onReset: () => void
  onRetry: () => void
  onNavigate: () => void
}

export function ProjectFilterList({
  projects,
  loading,
  error,
  activeProjectId,
  onSelect,
  onReset,
  onRetry,
  onNavigate,
}: ProjectFilterListProps): JSX.Element {
  const { t } = useTranslation()
  const showSkeleton = loading && projects.length === 0 && !error

  return (
    <section aria-label={t('sidebar.projectsHeading')} className="space-y-1">
      <div className="flex items-center justify-between gap-2 px-1">
        <h2 className="min-w-0 truncate text-[11px] font-medium uppercase tracking-[0.16em] text-slate-500">
          {t('sidebar.projectsHeading')}
        </h2>
        <Link
          to="/projects"
          onClick={onNavigate}
          aria-label={t('sidebar.manageProjects')}
          title={t('sidebar.manageProjects')}
          className="shrink-0 rounded-md p-1 text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <SettingsIcon className="h-3.5 w-3.5" />
        </Link>
      </div>

      {showSkeleton ? (
        <div className="space-y-1 px-1" aria-hidden="true">
          {Array.from({ length: 3 }, (_, index) => (
            <div key={index} className="h-7 animate-pulse rounded-lg bg-white/[0.04]" />
          ))}
        </div>
      ) : error && projects.length === 0 ? (
        <div
          role="alert"
          className="mx-1 rounded-lg border border-red-500/20 bg-red-500/10 px-2.5 py-2 text-[11px] text-red-200"
        >
          <p>{t('sidebar.projectsLoadError')}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-1 font-medium text-red-100 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('common.retry')}
          </button>
        </div>
      ) : (
        <div className="no-scrollbar max-h-[7.5rem] space-y-0.5 overflow-y-auto px-0.5">
          {activeProjectId ? (
            <button
              type="button"
              onClick={onReset}
              className="flex w-full items-center gap-2 rounded-lg border border-transparent px-2.5 py-1.5 text-left text-xs text-slate-400 transition-colors hover:border-white/[0.06] hover:bg-white/[0.035] hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span className="truncate">{t('sidebar.allChats')}</span>
            </button>
          ) : null}

          {projects.map((project) => {
            const active = project.id === activeProjectId
            return (
              <div
                key={project.id}
                className={cn(
                  'flex items-center gap-0.5 rounded-lg border p-0.5',
                  active
                    ? 'border-accent/25 bg-accent/[0.08]'
                    : 'border-transparent',
                )}
              >
                <Link
                  to={`/projects/${project.id}`}
                  onClick={onNavigate}
                  aria-label={t('sidebar.openProjectAria', { name: project.name })}
                  title={t('sidebar.openProjectAria', { name: project.name })}
                  className={cn(
                    'flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    active
                      ? 'text-accent-soft'
                      : 'text-slate-300 hover:bg-white/[0.035] hover:text-slate-100',
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{project.name}</span>
                  <span
                    className={cn(
                      'shrink-0 rounded bg-white/[0.05] px-1.5 py-0.5 text-[10px]',
                      active ? 'text-accent-soft' : 'text-slate-500',
                    )}
                  >
                    {t('common.chatCount', {
                      count: project.conversation_count,
                      formattedCount: formatNumber(project.conversation_count),
                    })}
                  </span>
                </Link>
                <button
                  type="button"
                  onClick={() => onSelect(project.id)}
                  aria-pressed={active}
                  aria-label={t('sidebar.projectFilterAria', { name: project.name })}
                  title={t('sidebar.projectFilterTitle', { name: project.name })}
                  className={cn(
                    'shrink-0 rounded-md p-1.5 text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    active && 'text-accent-soft',
                  )}
                >
                  <FilterIcon className="h-3.5 w-3.5" />
                </button>
              </div>
            )
          })}

          {projects.length === 0 ? (
            <p className="px-3 py-2 text-[11px] text-slate-500">{t('sidebar.noProjects')}</p>
          ) : null}
        </div>
      )}

      {error && projects.length > 0 ? (
        <div className="flex items-center gap-2 px-2 text-[11px] text-red-300">
          <span className="min-w-0 flex-1 truncate">{t('sidebar.projectsLoadError')}</span>
          <button
            type="button"
            onClick={onRetry}
            className="shrink-0 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('common.retry')}
          </button>
        </div>
      ) : null}

      {loading && projects.length > 0 ? (
        <div className="flex justify-center py-1">
          <Spinner size="sm" label={t('projects.loading')} />
        </div>
      ) : null}
    </section>
  )
}
