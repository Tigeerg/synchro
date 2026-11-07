import { useTranslation } from 'react-i18next'
import { AlertIcon, CloseIcon } from '../ui/Icons'

interface ChatActionErrorProps {
  message: string
  onDismiss: () => void
}

export function ChatActionError({ message, onDismiss }: ChatActionErrorProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div
      role="alert"
      className="flex items-start gap-2 border-b border-red-500/20 bg-red-500/10 px-4 py-2 text-sm text-red-200"
    >
      <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
      <span className="min-w-0 flex-1">{message}</span>
      <button
        type="button"
        onClick={onDismiss}
        aria-label={t('common.hideError')}
        className="rounded p-0.5 hover:bg-elevated/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <CloseIcon className="h-4 w-4" />
      </button>
    </div>
  )
}
