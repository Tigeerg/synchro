import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import { useState } from 'react'
import { useAuth } from '../../auth/AuthContext'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { formatNumber } from '../../lib/format'
import { Logo } from '../brand/Logo'
import { ConversationFilters } from '../chat/ConversationFilters'
import { ConversationListPanel } from '../chat/ConversationListPanel'
import { Button } from '../ui/Button'
import { CloseIcon } from '../ui/Icons'
import { ThemeToggle } from '../../theme/ThemeToggle'
import { UserPresetManagerModal } from '../userPresets/UserPresetManagerModal'
import { AssistantTodayWidget } from './AssistantTodayWidget'
import { PresetSection } from './PresetSection'
import { ProjectAccordionList } from './ProjectAccordionList'
import { SidebarActions } from './SidebarActions'
import { SidebarCollapsedRail, SidebarCollapseButton } from './SidebarCollapse'
import { SidebarErrorNotice } from './SidebarErrorNotice'
import { SidebarSearch } from './SidebarSearch'
import { UserMenu } from './UserMenu'

interface SidebarProps {
  open: boolean
  onClose: () => void
  /** Desktop collapse state; the mobile drawer always shows the full panel. */
  collapsed: boolean
  onToggleCollapse: () => void
}

export function Sidebar({ open, onClose, collapsed, onToggleCollapse }: SidebarProps): JSX.Element {
  const { t } = useTranslation()
  const { user } = useAuth()
  const userId = user?.id ?? null
  const [managePresetsOpen, setManagePresetsOpen] = useState(false)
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
    userPresets,
    creatingUserPresetKey,
    startUserPresetChat,
    startFlow,
    startingFlow,
    flowError,
    clearFlowError,
    flowConversationId,
  } = useWorkspace()
  const { pathname } = useLocation()
  const flowActive = Boolean(flowConversationId) && pathname === `/c/${flowConversationId}`
  const sidebarError = createError ?? flowError ?? presetChatError

  const hasActiveFilters =
    Boolean(filters.q.trim()) || filters.pinnedOnly || filters.showArchived || Boolean(filters.tagId)

  const heading = filters.showArchived ? t('sidebar.archiveHeading') : t('sidebar.chatsHeading')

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
          'fixed inset-y-0 left-0 z-40 flex-col border-r border-line bg-surface/95 lg:bg-surface/55 lg:backdrop-blur-xl',
          'lg:static lg:z-auto lg:max-w-none lg:bg-surface/55',
          collapsed ? 'lg:w-14' : 'lg:w-[310px]',
          open ? 'flex' : 'hidden lg:flex',
        )}
      >
        {collapsed ? <SidebarCollapsedRail onExpand={onToggleCollapse} /> : null}

        <div
          className={cn(
            'safe-top flex items-center gap-2 px-4 pb-3 pt-3',
            collapsed && 'lg:hidden',
          )}
        >
          <Link
            to="/"
            onClick={onClose}
            className="min-w-0 flex-1 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            aria-label={t('sidebar.home')}
          >
            <Logo compact />
          </Link>
          <SidebarCollapseButton onToggle={onToggleCollapse} />
          <ThemeToggle className="shrink-0" />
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

        <div className={cn('space-y-3 px-3', collapsed && 'lg:hidden')}>
          <SidebarActions
            flowActive={flowActive}
            startingFlow={startingFlow}
            onStartFlow={() => void startFlow()}
            creatingChat={creatingChat}
            onStartChat={() => void startNewChat()}
          />

          <PresetSection
            presets={presets}
            loading={catalogLoading}
            creatingKey={creatingPresetKey}
            onStart={(presetKey) => void startPresetChat(presetKey)}
            userId={userId}
            userPresets={userPresets}
            creatingUserPresetKey={creatingUserPresetKey}
            onStartUserPreset={(presetId) => void startUserPresetChat(presetId)}
            onManage={() => setManagePresetsOpen(true)}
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
          <AssistantTodayWidget onNavigate={onClose} />
        </div>

        <div className={cn('mt-1 min-h-0 flex-1 overflow-y-auto px-2 pb-2', collapsed && 'lg:hidden')}>
          <ProjectAccordionList
            projects={projects}
            loading={projectsLoading}
            error={projectsError}
            onRetry={() => void refreshProjects()}
            onNavigate={onClose}
            userId={userId}
          />

          <div className="mt-2 flex items-center justify-between gap-2 border-t border-line pt-2">
            <div className="flex min-w-0 items-center gap-1.5">
              <h2 className="min-w-0 truncate text-[11px] font-medium uppercase tracking-[0.16em] text-content-muted">
                {heading}
              </h2>
              <ConversationFilters />
            </div>
            <span className="shrink-0 text-[11px] text-content-muted">
              {t('common.chatCount', { count: total, formattedCount: formatNumber(total) })}
            </span>
          </div>

          <div className="mt-1">
            <ConversationListPanel
              conversations={conversations}
              presets={presets}
              userPresets={userPresets}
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
                })
              }}
              onNavigate={onClose}
            />
          </div>
        </div>

        <div className={cn('border-t border-line p-2', collapsed && 'lg:hidden')}>
          <div className="safe-bottom">
            <Link
              to="/changelog"
              className="block px-2 pb-1 text-[11px] tabular-nums text-content-muted hover:text-content"
              title={t('changelog.title')}
            >
              v{__APP_VERSION__}
            </Link>
            <UserMenu />
          </div>
        </div>
      </aside>

      <UserPresetManagerModal
        open={managePresetsOpen}
        onClose={() => setManagePresetsOpen(false)}
      />
    </>
  )
}