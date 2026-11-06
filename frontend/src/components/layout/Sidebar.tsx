import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Logo } from '../brand/Logo'
import { ConversationFilters } from '../chat/ConversationFilters'
import { ConversationListPanel } from '../chat/ConversationListPanel'
import { Button } from '../ui/Button'
import { CloseIcon } from '../ui/Icons'
import { LanguageSwitch } from '../ui/LanguageSwitch'
import { PresetSection } from './PresetSection'
import { ProjectFilterList } from './ProjectFilterList'
import { SidebarActions } from './SidebarActions'
import { SidebarErrorNotice } from './SidebarErrorNotice'
import { SidebarSearch } from './SidebarSearch'
import { UserMenu } from './UserMenu'

interface SidebarProps {
  open: boolean
  onClose: () => void
}

export function Sidebar({ open, onClose }: SidebarProps): JSX.Element {
  const { t } = useTranslation()
  const {
    conversations,
    total,
    conversationsLoading,
    conversationsError,
    refreshConversations,
    filters,
    setFilters,
    presets,
    catalogLoading,
    projects,
    projectsLoading,
    projectsError,
    refreshProjects,
    startNewChat,
    creatingChat,
    createError,
    clearCreateError,
    startPresetChat,
    creatingPresetKey,
    presetChatError,
    clearPresetChatError,
    startFlow,
    startingFlow,
    flowError,
    clearFlowError,
    flowConversationId,
  } = useWorkspace()
  const { pathname } = useLocation()
  const flowActive = Boolean(flowConversationId) && pathname === `/c/${flowConversationId}`
  const sidebarError = createError ?? flowError ?? presetChatError
  const activeProject = projects.find((project) => project.id === filters.projectId) ?? null

  const hasActiveFilters =
    Boolean(filters.q.trim()) ||
    filters.pinnedOnly ||
    filters.showArchived ||
    Boolean(filters.tagId) ||
    Boolean(filters.projectId)

  const heading = activeProject
    ? t('sidebar.projectChatsHeading', { name: activeProject.name })
    : filters.showArchived
      ? t('sidebar.archiveHeading')
      : t('sidebar.chatsHeading')

  function toggleProject(projectId: string): void {
    setFilters({ projectId: filters.projectId === projectId ? '' : projectId })
  }

  return (
    <>
      {open ? (
        <button
          type="button"
          aria-label={t('common.closeChats')}
          onClick={onClose}
          className="fixed inset-0 z-30 bg-black/65 backdrop-blur-sm lg:hidden"
        />
      ) : null}
      <aside
        aria-label={t('sidebar.label')}
        className={cn(
          'fixed inset-y-0 left-0 z-40 w-[87vw] max-w-[330px] flex-col border-r border-white/[0.06] bg-ink-900/95 backdrop-blur-xl',
          'lg:static lg:z-auto lg:w-[310px] lg:max-w-none lg:bg-ink-900/55',
          open ? 'flex' : 'hidden lg:flex',
        )}
      >
        <div className="safe-top flex items-center gap-2 px-4 pb-3 pt-3">
          <Link
            to="/"
            onClick={onClose}
            className="min-w-0 flex-1 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            aria-label={t('sidebar.home')}
          >
            <Logo compact />
          </Link>
          <LanguageSwitch className="shrink-0" />
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            className="lg:hidden"
            aria-label={t('common.closeChats')}
          >
            <CloseIcon />
          </Button>
        </div>

        <div className="space-y-3 px-3">
          <SidebarActions
            flowActive={flowActive}
            startingFlow={startingFlow}
            onStartFlow={() => void startFlow()}
            creatingChat={creatingChat}
            onStartChat={() => void startNewChat()}
          />

          {sidebarError ? (
            <SidebarErrorNotice
              message={sidebarError}
              onDismiss={() => {
                if (createError) {
                  clearCreateError()
                }
                if (flowError) {
                  clearFlowError()
                }
                if (presetChatError) {
                  clearPresetChatError()
                }
              }}
            />
          ) : null}

          <SidebarSearch />

          <ProjectFilterList
            projects={projects}
            loading={projectsLoading}
            error={projectsError}
            activeProjectId={filters.projectId}
            onSelect={toggleProject}
            onReset={() => setFilters({ projectId: '' })}
            onRetry={() => void refreshProjects()}
            onNavigate={onClose}
          />
        </div>
        <div className="mt-3 flex items-center justify-between gap-2 border-t border-white/[0.06] px-4 pt-3">
          <div className="flex min-w-0 items-center gap-1.5">
            <h2 className="min-w-0 truncate text-[11px] font-medium uppercase tracking-[0.16em] text-slate-500">
              {heading}
            </h2>
            <ConversationFilters />
          </div>
          <span className="shrink-0 text-[11px] text-slate-500">
            {t('common.chatCount', { count: total, formattedCount: formatNumber(total) })}
          </span>
        </div>
        <div className="mt-1 min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          <ConversationListPanel
            conversations={conversations}
            presets={presets}
            loading={conversationsLoading}
            error={conversationsError}
            hasActiveFilters={hasActiveFilters}
            onRetry={() => void refreshConversations()}
            onResetFilters={() => {
              setFilters({
                q: '',
                pinnedOnly: false,
                showArchived: false,
                tagId: '',
                projectId: '',
              })
            }}
            onNavigate={onClose}
          />
        </div>

        <div className="border-t border-white/[0.06] p-2">
          <PresetSection
            presets={presets}
            loading={catalogLoading}
            creatingKey={creatingPresetKey}
            onStart={(presetKey) => void startPresetChat(presetKey)}
          />
          <div className="safe-bottom pt-1">
            <UserMenu />
          </div>
        </div>
      </aside>
    </>
  )
}
