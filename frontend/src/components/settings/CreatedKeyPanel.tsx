import { useTranslation } from 'react-i18next'
import { Button } from '../ui/Button'
import { CopyButton } from '../ui/CopyButton'
import { CheckIcon } from '../ui/Icons'

interface CreatedKeyPanelProps {
  name: string
  keyValue: string
  onDismiss: () => void
}

export function CreatedKeyPanel({ name, keyValue, onDismiss }: CreatedKeyPanelProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div className="mt-4 rounded-xl border border-mint/25 bg-mint/[0.07] p-3">
      <div className="flex items-center gap-2 text-sm font-medium text-mint-soft">
        <CheckIcon className="h-4 w-4" />
        {t('devices.createdTitle', { name })}
      </div>
      <p className="mt-1 text-xs text-mint-soft/80">{t('devices.createdDescription')}</p>
      <div className="mt-3 flex items-center gap-2">
        <code className="min-w-0 flex-1 overflow-x-auto rounded-lg border border-white/10 bg-ink-950/70 px-3 py-2 font-mono text-xs text-slate-200">
          {keyValue}
        </code>
        <CopyButton text={keyValue} showLabel />
      </div>
      <Button size="sm" variant="ghost" className="mt-2" onClick={onDismiss}>
        {t('devices.saved')}
      </Button>
    </div>
  )
}
