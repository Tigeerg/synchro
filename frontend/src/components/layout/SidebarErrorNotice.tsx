import { useTranslation } from 'react-i18next'
import { CloseIcon } from '../ui/Icons'

interface SidebarErrorNoticeProps {
  message: string
  onDismiss: () => void
}

export function SidebarErrorNotice({
  message,
  onDismiss,
}: SidebarErrorNoticeProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
    >
      <span className="min-w-0 flex-1">{message}</span>
      <button
        type="button"
        onClick={onDismiss}
        className="shrink-0 rounded p-0.5 hover:bg-elevated/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        aria-label={t('common.hideError')}
      >
        <CloseIcon className="h-3.5 w-3.5" />
      </button>
    </div>
  )
}
