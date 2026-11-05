import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Outlet, useLocation } from 'react-router-dom'
import { ShellContext } from './ShellContext'
import { Sidebar } from './Sidebar'
import { OfflineBanner } from './OfflineBanner'

export function WorkspaceLayout(): JSX.Element {
  const { t } = useTranslation()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()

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
      <div className="relative flex h-[100dvh] w-full overflow-hidden bg-ink-950 text-slate-200">
        <a
          href="#main-content"
          className="sr-only z-[60] rounded-lg bg-accent px-3 py-2 text-sm font-medium text-ink-950 focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
        >
          {t('common.skipToContent')}
        </a>
        <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
        <main
          id="main-content"
          className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden pt-[env(safe-area-inset-top)]"
        >
          <OfflineBanner />
          <Outlet />
        </main>
      </div>
    </ShellContext.Provider>
  )
}
