import { useTranslation } from 'react-i18next'
import type { QueuedMessage } from '../../hooks/useChatStream'
import { Button } from '../ui/Button'
import { CloseIcon } from '../ui/Icons'

interface QueueChipsProps {
  queue: QueuedMessage[]
  onCancel: (id: string) => void
}

export function QueueChips({ queue, onCancel }: QueueChipsProps): JSX.Element | null {
  const { t } = useTranslation()
  if (queue.length === 0) {
    return null
  }

  // The first queued item is drained next once the current stream settles, so it
  // is reported as "sending"; the rest become cancellable previews.
  const [, ...rest] = queue

  return (
    <div className="mt-2 space-y-1.5">
      <p className="px-1 text-[11px] font-medium text-content-muted">{t('composer.queueCount', { count: queue.length })}</p>
      <ul className="flex flex-wrap gap-1.5" aria-label={t('composer.queueCount', { count: queue.length })}>
        <li>
          <span className="inline-flex max-w-full items-center gap-1 rounded-lg border border-accent/25 bg-accent/10 px-2 py-1 text-xs leading-4 text-accent-100">
            <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-accent" />
            {t('composer.queueSending')}
          </span>
        </li>
        {rest.map((item) => (
          <li key={item.id} className="max-w-full">
            <span className="inline-flex max-w-full items-center gap-1 rounded-lg border border-line bg-surface-muted/80 py-0.5 pl-2 pr-0.5 text-xs leading-4 text-content-muted">
              <span
                className="truncate"
                title={item.content}
                aria-label={`${t('composer.queuePreview')}: ${item.content}`}
              >
                {item.content}
              </span>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => onCancel(item.id)}
                aria-label={t('composer.queueCancel')}
                title={t('composer.queueCancel')}
                className="h-5 w-5 shrink-0 rounded-md"
              >
                <CloseIcon className="h-3 w-3" />
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}