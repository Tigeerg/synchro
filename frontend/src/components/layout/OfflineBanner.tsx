import { useTranslation } from 'react-i18next'
import { useOnlineStatus } from '../../hooks/useOnlineStatus'
import { WifiOffIcon } from '../ui/Icons'

export function OfflineBanner(): JSX.Element | null {
  const { t } = useTranslation()
  const online = useOnlineStatus()

  if (online) {
    return null
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-center gap-2 border-b border-amber-400/20 bg-amber-400/10 px-4 py-2 text-xs text-amber-100"
    >
      <WifiOffIcon className="h-4 w-4 shrink-0" />
      <span>{t('offline.message')}</span>
    </div>
  )
}
