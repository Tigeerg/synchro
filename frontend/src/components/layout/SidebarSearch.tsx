import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { CloseIcon, SearchIcon } from '../ui/Icons'

export function SidebarSearch(): JSX.Element {
  const { t } = useTranslation()
  const { filters, setFilters } = useWorkspace()
  const [search, setSearch] = useState(filters.q)
  const debouncedSearch = useDebouncedValue(search, 300)

  useEffect(() => {
    setFilters({ q: debouncedSearch })
  }, [debouncedSearch, setFilters])

  // External resets only clear the query, so mirror an empty filter without
  // clobbering a newer value while the debounce is still pending.
  useEffect(() => {
    if (!filters.q) {
      setSearch('')
    }
  }, [filters.q])

  return (
    <div className="relative">
      <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
      <input
        type="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder={t('sidebar.searchPlaceholder')}
        aria-label={t('sidebar.searchPlaceholder')}
        maxLength={200}
        className="h-10 w-full rounded-xl border border-white/[0.16] bg-ink-950/60 pl-9 pr-9 text-sm text-slate-200 placeholder:text-slate-400 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
      />
      {search ? (
        <button
          type="button"
          onClick={() => setSearch('')}
          aria-label={t('sidebar.clearSearch')}
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:bg-white/5 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <CloseIcon className="h-3.5 w-3.5" />
        </button>
      ) : null}
    </div>
  )
}
