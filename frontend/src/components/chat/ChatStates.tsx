import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, MenuIcon } from '../ui/Icons'

interface ChatSkeletonProps {
  onOpenSidebar: () => void
}

/**
 * Compact loading state shown while a chat that is not yet cached loads. It
 * keeps the tab bar and sidebar mounted (no full-screen spinner) so switching
 * chats never blank the whole page.
 */
export function ChatSkeleton({ onOpenSidebar }: ChatSkeletonProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2 lg:hidden">
        <Button
          variant="ghost"
          size="icon"
          onClick={onOpenSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <div className="h-4 w-40 animate-pulse rounded bg-white/10" aria-hidden="true" />
      </div>
      <div
        className="min-h-0 flex-1 overflow-y-auto px-4 py-4"
        aria-busy="true"
        aria-label={t('chat.loading')}
      >
        <div className="space-y-3">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              key={index}
              className={cn(
                'h-10 animate-pulse rounded-xl bg-white/[0.04]',
                index % 2 === 1 ? 'ml-auto w-3/4' : 'w-2/3',
              )}
            />
          ))}
        </div>
      </div>
    </div>
  )
}

interface ChatErrorStateProps {
  message: string
  onRetry: () => void
  onBack: () => void
  onOpenSidebar: () => void
}

export function ChatErrorState({
  message,
  onRetry,
  onBack,
  onOpenSidebar,
}: ChatErrorStateProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2 lg:hidden">
        <Button
          variant="ghost"
          size="icon"
          onClick={onOpenSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
      </div>
      <div className="flex flex-1 items-center justify-center">
        <EmptyState
          icon={<AlertIcon className="h-6 w-6" />}
          title={t('chat.errorTitle')}
          description={message}
          action={
            <div className="flex items-center gap-2">
              <Button variant="secondary" onClick={onBack}>
                {t('chat.backToList')}
              </Button>
              <Button variant="primary" onClick={onRetry}>
                {t('common.retry')}
              </Button>
            </div>
          }
        />
      </div>
    </div>
  )
}