import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useShell } from '../components/layout/ShellContext'
import { AdminDiagnosticsView } from '../components/admin/AdminDiagnosticsView'
import { Button } from '../components/ui/Button'
import { ChevronLeftIcon, MenuIcon } from '../components/ui/Icons'

/**
 * Standalone diagnostics page. Its content is the reusable
 * {@link AdminDiagnosticsView}; this wrapper only adds the page header. The
 * current menu and router use the new admin panel instead, so this wrapper is
 * kept for backward compatibility.
 */
export function AdminDiagnosticsPage(): JSX.Element {
  const { t } = useTranslation()
  const { openSidebar } = useShell()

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
          className="inline-flex shrink-0 items-center gap-1 rounded-xl px-2 text-sm text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4 shrink-0" />
          <span className="whitespace-nowrap">{t('diagnostics.backToChats')}</span>
        </Link>
        <h1 className="min-w-0 truncate text-base font-semibold text-content">{t('diagnostics.title')}</h1>
      </header>
      <AdminDiagnosticsView />
    </div>
  )
}
