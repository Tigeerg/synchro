import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { ArchiveIcon, CloseIcon, PinIcon } from '../ui/Icons'

const toggleClasses = (active: boolean) =>
  cn(
    'inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
    active
      ? 'border-accent/30 bg-accent/10 text-accent-soft'
      : 'border-line bg-elevated/[0.05] text-content-muted hover:text-content',
  )

export function ConversationFilters(): JSX.Element {
  const { t } = useTranslation()
  const { filters, setFilters } = useWorkspace()
  const hasFilters = filters.pinnedOnly || filters.showArchived

  return (
    <div className="flex items-center gap-1">
      <button
        type="button"
        aria-pressed={filters.pinnedOnly}
        aria-label={t('filters.pinned')}
        title={t('filters.pinned')}
        onClick={() => setFilters({ pinnedOnly: !filters.pinnedOnly })}
        className={toggleClasses(filters.pinnedOnly)}
      >
        <PinIcon className="h-3.5 w-3.5" />
      </button>
      <button
        type="button"
        aria-pressed={filters.showArchived}
        aria-label={t('filters.archive')}
        title={t('filters.archive')}
        onClick={() => setFilters({ showArchived: !filters.showArchived })}
        className={toggleClasses(filters.showArchived)}
      >
        <ArchiveIcon className="h-3.5 w-3.5" />
      </button>
      {hasFilters ? (
        <button
          type="button"
          onClick={() => setFilters({ pinnedOnly: false, showArchived: false })}
          aria-label={t('filters.reset')}
          title={t('filters.reset')}
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <CloseIcon className="h-3.5 w-3.5" />
        </button>
      ) : null}
    </div>
  )
}