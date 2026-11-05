import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { ArchiveIcon, PinIcon } from '../ui/Icons'

export function ConversationFilters(): JSX.Element {
  const { t } = useTranslation()
  const { filters, setFilters, tags, tagsLoading } = useWorkspace()
  const hasFilters = filters.pinnedOnly || filters.showArchived || Boolean(filters.tagId)

  return (
    <div className="space-y-2">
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
      </div>
      <div className="flex items-center gap-2">
        <label htmlFor="tag-filter" className="sr-only">
          {t('filters.tagLabel')}
        </label>
        <select
          id="tag-filter"
          value={filters.tagId}
          onChange={(event) => setFilters({ tagId: event.target.value })}
          className="h-8 min-w-0 flex-1 rounded-lg border border-white/[0.07] bg-ink-850 px-2 text-xs text-slate-300 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
        >
          <option value="">
            {tagsLoading ? t('filters.loadingTags') : t('filters.allTags')}
          </option>
          {tags.map((tag) => (
            <option key={tag.id} value={tag.id}>
              {tag.name}
            </option>
          ))}
        </select>
        {hasFilters ? (
          <button
            type="button"
            onClick={() => setFilters({ pinnedOnly: false, showArchived: false, tagId: '' })}
            className="shrink-0 rounded-lg px-2 py-1 text-xs text-slate-400 transition-colors hover:bg-white/5 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('filters.reset')}
          </button>
        ) : null}
      </div>
    </div>
  )
}
