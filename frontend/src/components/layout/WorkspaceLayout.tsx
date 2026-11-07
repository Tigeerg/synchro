import { Suspense, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Outlet, useLocation } from 'react-router-dom'
import { Spinner } from '../ui/Spinner'
import { useAuth } from '../../auth/AuthContext'
import { useSidebarCollapsed } from '../../hooks/useSidebarCollapsed'
import { ShellContext } from './ShellContext'
import { Sidebar } from './Sidebar'
import { OfflineBanner } from './OfflineBanner'

export function WorkspaceLayout(): JSX.Element {
  const { t } = useTranslation()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()
  const { user } = useAuth()
  const { collapsed: sidebarCollapsed, toggleCollapsed: toggleSidebarCollapsed } =
    useSidebarCollapsed(user?.id ?? null)

  useEffect(() => {
    setSidebarOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (!sidebarOpen) {
      return
    }
    function handleKeyDown(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        setSidebarOpen(false)
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [sidebarOpen])

  const shellValue = useMemo(
    () => ({
      openSidebar: () => setSidebarOpen(true),
      closeSidebar: () => setSidebarOpen(false),
    }),
    [],
  )

  return (
    <ShellContext.Provider value={shellValue}>
      <div className="relative flex h-[100dvh] w-full overflow-hidden bg-app text-content">
        <a
          href="#main-content"
          className="sr-only z-[60] rounded-lg bg-accent px-3 py-2 text-sm font-medium text-ink-950 focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
        >
          {t('common.skipToContent')}
        </a>
        <Sidebar
          open={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          collapsed={sidebarCollapsed}
          onToggleCollapse={toggleSidebarCollapsed}
        />
        <main
          id="main-content"
          className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden pt-[env(safe-area-inset-top)]"
        >
          <OfflineBanner />
          <Suspense
            fallback={
              <div className="flex flex-1 items-center justify-center py-16">
                <Spinner size="lg" label={t('common.loading')} />
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>
      </div>
    </ShellContext.Provider>
  )
}
