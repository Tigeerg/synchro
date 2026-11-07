import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { Project } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { useProjectChats } from '../../hooks/useProjectChats'
import { ConversationItem } from '../chat/ConversationItem'
import { ArrowUpRightIcon, ChevronDownIcon, FolderIcon, SettingsIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ProjectAccordionListProps {
  projects: Project[]
  loading: boolean
  error: string | null
  onRetry: () => void
  onNavigate: () => void
  userId: string | null
}

interface ProjectRowProps {
  project: Project
  onNavigate: () => void
  userId: string | null
}

function ProjectRow({ project, onNavigate, userId }: ProjectRowProps): JSX.Element {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const chats = useProjectChats(project.id, open, userId)
  const triggerId = `project-trigger-${project.id}`
  const panelId = `project-panel-${project.id}`
  const showSkeleton = chats.loading && chats.items.length === 0 && !chats.error

  return (
    <div className="rounded-lg border border-transparent">
      <div className="flex min-w-0 items-center gap-0.5">
        <button
          type="button"
          id={triggerId}
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={t('sidebar.projectExpandAria', { name: project.name })}
          onClick={() => setOpen((value) => !value)}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent hover:bg-elevated/[0.07]"
        >
          <ChevronDownIcon
            className={cn(
              'h-3.5 w-3.5 shrink-0 text-content-muted transition-transform',
              open && 'rotate-180',
            )}
          />
          <span
            aria-hidden="true"
            className="h-2 w-2 shrink-0 rounded-full"
            style={{
              backgroundColor: project.color ?? '#334155',
              boxShadow: project.color ? `0 0 0 1px rgba(255,255,255,0.15)` : undefined,
            }}
          />
          <FolderIcon className="h-3.5 w-3.5 shrink-0 text-content-muted" />
          <span className="min-w-0 flex-1 truncate text-content-muted">{project.name}</span>
          <span className="shrink-0 rounded bg-elevated/[0.05] px-1.5 py-0.5 text-[10px] text-content-muted">
            {t('common.chatCount', {
              count: project.conversation_count,
              formattedCount: formatNumber(project.conversation_count),
            })}
          </span>
        </button>
        <Link
          to={`/projects/${project.id}`}
          onClick={onNavigate}
          aria-label={t('sidebar.openProjectAria', { name: project.name })}
          title={t('sidebar.openProjectAria', { name: project.name })}
          className="shrink-0 rounded-md p-1.5 text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ArrowUpRightIcon className="h-3.5 w-3.5" />
        </Link>
      </div>

      {open ? (
        <div id={panelId} role="region" aria-labelledby={triggerId} className="mt-1">
          {showSkeleton ? (
            <div className="space-y-1 pl-6 pr-1" aria-hidden="true">
              {Array.from({ length: 2 }, (_, index) => (
                <div key={index} className="h-8 animate-pulse rounded-lg bg-elevated/[0.06]" />
              ))}
            </div>
          ) : chats.error && chats.items.length === 0 ? (
            <div
              role="alert"
              className="mx-1 ml-6 rounded-lg border border-red-500/20 bg-red-500/10 px-2.5 py-1.5 text-[11px] text-red-200"
            >
              <p>{chats.error}</p>
              <button
                type="button"
                onClick={() => void chats.reload()}
                className="mt-1 font-medium text-red-100 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('common.retry')}
              </button>
            </div>
          ) : chats.items.length === 0 ? (
            <p className="px-3 py-2 pl-6 text-[11px] text-content-muted">{t('sidebar.projectNoChats')}</p>
          ) : (
            <>
              <nav
                aria-label={t('sidebar.projectChatsLabel')}
                className="space-y-1 pl-6 pr-1"
              >
                {chats.items.map((conversation) => (
                  <ConversationItem
                    key={conversation.id}
                    conversation={conversation}
                    onNavigate={onNavigate}
                  />
                ))}
              </nav>
              {chats.loading && chats.items.length > 0 ? (
                <div className="flex justify-center py-1">
                  <Spinner size="sm" label={t('common.loadingChats')} />
                </div>
              ) : null}
              {chats.error && chats.items.length > 0 ? (
                <div className="ml-6 flex items-center gap-2 px-2 text-[11px] text-red-300">
                  <span className="min-w-0 flex-1 truncate">{chats.error}</span>
                  <button
                    type="button"
                    onClick={() => void chats.reload()}
                    className="shrink-0 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {t('common.retry')}
                  </button>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </div>
  )
}

export function ProjectAccordionList({
  projects,
  loading,
  error,
  onRetry,
  onNavigate,
  userId,
}: ProjectAccordionListProps): JSX.Element {
  const { t } = useTranslation()
  const showSkeleton = loading && projects.length === 0 && !error

  return (
    <section aria-label={t('sidebar.projectsHeading')} className="space-y-1">
      <div className="flex items-center justify-between gap-2 px-1">
        <h2 className="min-w-0 truncate text-[11px] font-medium uppercase tracking-[0.16em] text-content-muted">
          {t('sidebar.projectsHeading')}
        </h2>
        <Link
          to="/projects"
          onClick={onNavigate}
          aria-label={t('sidebar.manageProjects')}
          title={t('sidebar.manageProjects')}
          className="shrink-0 rounded-md p-1 text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <SettingsIcon className="h-3.5 w-3.5" />
        </Link>
      </div>

      {showSkeleton ? (
        <div className="space-y-1 px-1" aria-hidden="true">
          {Array.from({ length: 3 }, (_, index) => (
            <div key={index} className="h-7 animate-pulse rounded-lg bg-elevated/[0.08]" />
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
          {projects.map((project) => (
            <ProjectRow
              key={project.id}
              project={project}
              onNavigate={onNavigate}
              userId={userId}
            />
          ))}
          {projects.length === 0 ? (
            <p className="px-3 py-2 text-[11px] text-content-muted">{t('sidebar.noProjects')}</p>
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