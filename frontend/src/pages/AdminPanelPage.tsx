import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { useShell } from '../components/layout/ShellContext'
import { AdminAnalyticsView } from '../components/admin/AdminAnalyticsView'
import { AdminAuditView } from '../components/admin/AdminAuditView'
import { AdminBugReportsView } from '../components/admin/AdminBugReportsView'
import { AdminDiagnosticsView } from '../components/admin/AdminDiagnosticsView'
import { AdminInvitesView } from '../components/admin/AdminInvitesView'
import { AdminOverviewView } from '../components/admin/AdminOverviewView'
import { AdminPlatformKeysView } from '../components/admin/AdminPlatformKeysView'
import { AdminSettingsView } from '../components/admin/AdminSettingsView'
import { AdminUsersView } from '../components/admin/AdminUsersView'
import { Button } from '../components/ui/Button'
import { AlertIcon, ChevronLeftIcon, MenuIcon, SettingsIcon } from '../components/ui/Icons'
import { Tabs } from '../components/ui/Tabs'

const TAB_KEYS = [
  { id: 'overview', key: 'admin.panel.tabs.overview' },
  { id: 'analytics', key: 'analytics.title' },
  { id: 'server', key: 'admin.panel.tabs.server' },
  { id: 'bugReports', key: 'admin.panel.tabs.bugReports' },
  { id: 'users', key: 'admin.panel.tabs.users' },
  { id: 'keys', key: 'admin.panel.tabs.keys' },
  { id: 'invites', key: 'admin.panel.tabs.invites' },
  { id: 'settings', key: 'admin.panel.tabs.settings' },
  { id: 'audit', key: 'admin.panel.tabs.audit' },
] as const
const TAB_IDS = TAB_KEYS.map((tab) => tab.id)
const DEFAULT_TAB = 'overview'

/** Tabs that are not implemented yet: they render a clean "Coming soon" state. */
function SoonPlaceholder(): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-4xl flex-col items-center justify-center gap-3 px-3 py-16 text-center">
        <SettingsIcon className="h-10 w-10 text-content-muted" />
        <h2 className="text-lg font-semibold text-content">{t('admin.panel.soonTitle')}</h2>
        <p className="max-w-sm text-sm text-content-muted">{t('admin.panel.soonDescription')}</p>
      </div>
    </div>
  )
}

/**
 * The single unified admin panel for the platform owner. One page at `/admin`
 * with top-level tabs; state lives in the URL `?tab=`.
 */
export function AdminPanelPage(): JSX.Element {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { openSidebar } = useShell()
  const [searchParams, setSearchParams] = useSearchParams()

  const isOwner = user?.is_owner === true
  const fromUrl = searchParams.get('tab')
  const tab = fromUrl && (TAB_IDS as readonly string[]).includes(fromUrl) ? fromUrl : DEFAULT_TAB

  function selectTab(next: string): void {
    setSearchParams(next === DEFAULT_TAB ? {} : { tab: next }, { replace: true })
  }

  if (!isOwner) {
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-4">
        <AlertIcon className="h-10 w-10 text-content-muted" />
        <h1 className="text-lg font-semibold text-content">{t('admin.panel.noAccessTitle')}</h1>
        <p className="max-w-sm text-center text-sm text-content-muted">{t('admin.panel.noAccessText')}</p>
        <Link
          to="/"
          className="mt-2 rounded-xl px-4 py-2 text-sm text-accent-soft hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {t('admin.panel.backToChats')}
        </Link>
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-1.5 border-b border-line px-3 py-2.5 sm:gap-2 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="shrink-0 lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <Link
          to="/"
          className="inline-flex shrink-0 items-center gap-1 rounded-xl px-2 py-2 text-sm text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4 shrink-0" />
          <span className="whitespace-nowrap">{t('admin.panel.backToChats')}</span>
        </Link>
        <h1 className="min-w-0 truncate text-base font-semibold text-content">{t('admin.panel.title')}</h1>
        <span className="shrink-0 rounded-full border border-accent/30 bg-accent/[0.12] px-2 py-0.5 text-[11px] font-medium text-accent-soft">
          {t('admin.panel.badge')}
        </span>
      </header>

      <Tabs
        idBase="adm"
        label={t('admin.panel.tabsLabel')}
        tabs={TAB_KEYS.map((tab) => ({ id: tab.id, label: t(tab.key) }))}
        active={tab}
        onChange={selectTab}
      />

      <div className="flex min-h-0 flex-1 flex-col" role="tabpanel" id="adm-panel" aria-label={t('admin.panel.title')}>
        {tab === 'overview' ? (
          <AdminOverviewView />
        ) : tab === 'analytics' ? (
          <AdminAnalyticsView />
        ) : tab === 'server' ? (
          <AdminDiagnosticsView />
        ) : tab === 'bugReports' ? (
          <AdminBugReportsView />
        ) : tab === 'invites' ? (
          <AdminInvitesView />
        ) : tab === 'keys' ? (
          <AdminPlatformKeysView />
        ) : tab === 'users' ? (
          <AdminUsersView />
        ) : tab === 'settings' ? (
          <AdminSettingsView />
        ) : tab === 'audit' ? (
          <AdminAuditView />
        ) : (
          <SoonPlaceholder />
        )}
      </div>
    </div>
  )
}
