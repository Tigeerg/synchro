import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Logo } from '../brand/Logo'
import { ConversationFilters } from '../chat/ConversationFilters'
import { ConversationListPanel } from '../chat/ConversationListPanel'
import { Button } from '../ui/Button'
import { CloseIcon, FlowIcon, FolderIcon, PlusIcon, SearchIcon } from '../ui/Icons'
import { LanguageSwitch } from '../ui/LanguageSwitch'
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
    startNewChat,
    creatingChat,
    createError,
    clearCreateError,
    startFlow,
    startingFlow,
    flowError,
    clearFlowError,
    flowConversationId,
  } = useWorkspace()
  const { pathname } = useLocation()
  const [search, setSearch] = useState(filters.q)
  const debouncedSearch = useDebouncedValue(search, 300)
  const flowActive = Boolean(flowConversationId) && pathname === `/c/${flowConversationId}`
  const sidebarError = createError ?? flowError

  useEffect(() => {
    setFilters({ q: debouncedSearch })
  }, [debouncedSearch, setFilters])

  const hasActiveFilters =
    Boolean(filters.q.trim()) || filters.pinnedOnly || filters.showArchived || Boolean(filters.tagId)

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
          <Button
            variant="secondary"
            className={cn(
              'w-full justify-start border-accent/25 bg-accent/[0.06] text-slate-100 hover:border-accent/40 hover:bg-accent/[0.12]',
              flowActive && 'border-accent/50 bg-accent/[0.14] text-accent-soft',
            )}
            onClick={() => void startFlow()}
            loading={startingFlow}
            icon={<FlowIcon className="h-4 w-4" />}
            aria-current={flowActive ? 'page' : undefined}
          >
            {t('sidebar.flow')}
          </Button>

          <Button
            variant="primary"
            className="w-full"
            onClick={() => void startNewChat()}
            loading={creatingChat}
            icon={<PlusIcon />}
          >
            {t('sidebar.newChat')}
          </Button>

          <NavLink
            to="/projects"
            onClick={onClose}
            className={({ isActive }) =>
              cn(
                'flex h-10 items-center gap-2 rounded-xl border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                isActive
                  ? 'border-accent/25 bg-accent/[0.08] text-accent-soft'
                  : 'border-white/[0.07] bg-white/[0.02] text-slate-300 hover:border-white/15 hover:bg-white/[0.05] hover:text-slate-100',
              )
            }
          >
            <FolderIcon className="h-4 w-4 shrink-0" />
            <span className="truncate">{t('sidebar.projects')}</span>
          </NavLink>

          {sidebarError ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
            >
              <span className="min-w-0 flex-1">{sidebarError}</span>
              <button
                type="button"
                onClick={() => {
                  if (createError) {
                    clearCreateError()
                  }
                  if (flowError) {
                    clearFlowError()
                  }
                }}
                className="shrink-0 rounded p-0.5 hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                aria-label={t('common.hideError')}
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          <div className="relative">
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder={t('sidebar.searchPlaceholder')}
              aria-label={t('sidebar.searchPlaceholder')}
              maxLength={200}
              className="h-10 w-full rounded-xl border border-white/[0.08] bg-ink-950/60 pl-9 pr-9 text-sm text-slate-200 placeholder:text-slate-500 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            {search ? (
              <button
                type="button"
                onClick={() => setSearch('')}
                aria-label={t('sidebar.clearSearch')}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-500 hover:bg-white/5 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>

          <ConversationFilters />
        </div>

        <div className="mt-3 flex items-center justify-between px-4">
          <h2 className="text-[11px] font-medium uppercase tracking-[0.16em] text-slate-500">
            {filters.showArchived ? t('sidebar.archiveHeading') : t('sidebar.chatsHeading')}
          </h2>
          <span className="text-[11px] text-slate-500">
            {t('common.chatCount', { count: total, formattedCount: formatNumber(total) })}
          </span>
        </div>

        <div className="mt-1 min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          <ConversationListPanel
            conversations={conversations}
            loading={conversationsLoading}
            error={conversationsError}
            hasActiveFilters={hasActiveFilters}
            onRetry={() => void refreshConversations()}
            onResetFilters={() => {
              setSearch('')
              setFilters({ q: '', pinnedOnly: false, showArchived: false, tagId: '' })
            }}
            onNavigate={onClose}
          />
        </div>

        <div className="safe-bottom border-t border-white/[0.06] p-2">
          <UserMenu />
        </div>
      </aside>
    </>
  )
}
