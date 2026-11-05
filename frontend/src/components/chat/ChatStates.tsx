import { useTranslation } from 'react-i18next'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, MenuIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ChatLoadingProps {
  onOpenSidebar: () => void
}

export function ChatLoading({ onOpenSidebar }: ChatLoadingProps): JSX.Element {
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
      <div className="flex flex-1 items-center justify-center gap-3 text-sm text-slate-400">
        <Spinner size="sm" />
        {t('chat.loading')}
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
