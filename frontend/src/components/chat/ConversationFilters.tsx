import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { ArchiveIcon, PinIcon } from '../ui/Icons'

export function ConversationFilters(): JSX.Element {
  const { t } = useTranslation()
  const { filters, setFilters } = useWorkspace()
  const hasFilters = filters.pinnedOnly || filters.showArchived

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        aria-pressed={filters.pinnedOnly}
        onClick={() => setFilters({ pinnedOnly: !filters.pinnedOnly })}
        className={cn(
          'inline-flex h-8 flex-1 items-center justify-center gap-1.5 rounded-lg border text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          filters.pinnedOnly
            ? 'border-accent/30 bg-accent/10 text-accent-soft'
            : 'border-white/[0.07] bg-white/[0.02] text-slate-400 hover:text-slate-200',
        )}
      >
        <PinIcon className="h-3.5 w-3.5" />
        {t('filters.pinned')}
      </button>
      <button
        type="button"
        aria-pressed={filters.showArchived}
        onClick={() => setFilters({ showArchived: !filters.showArchived })}
        className={cn(
          'inline-flex h-8 flex-1 items-center justify-center gap-1.5 rounded-lg border text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          filters.showArchived
            ? 'border-accent/30 bg-accent/10 text-accent-soft'
            : 'border-white/[0.07] bg-white/[0.02] text-slate-400 hover:text-slate-200',
        )}
      >
        <ArchiveIcon className="h-3.5 w-3.5" />
        {t('filters.archive')}
      </button>
      {hasFilters ? (
        <button
          type="button"
          onClick={() => setFilters({ pinnedOnly: false, showArchived: false })}
          className="shrink-0 rounded-lg px-2 py-1 text-xs text-slate-400 transition-colors hover:bg-white/5 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {t('filters.reset')}
        </button>
      ) : null}
    </div>
  )
}
