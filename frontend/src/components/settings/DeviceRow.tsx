import { useTranslation } from 'react-i18next'
import type { Device } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { Button } from '../ui/Button'
import { KeyIcon, TrashIcon } from '../ui/Icons'

interface DeviceRowProps {
  device: Device
  onRevoke: (device: Device) => void
}

export function DeviceRow({ device, onRevoke }: DeviceRowProps): JSX.Element {
  const { t } = useTranslation()
  const created = formatDateTime(device.created_at)
  const meta = device.last_used_at
    ? t('devices.metaUsed', {
        prefix: device.key_prefix,
        created,
        used: formatDateTime(device.last_used_at),
      })
    : t('devices.metaNeverUsed', { prefix: device.key_prefix, created })

  return (
    <li className="flex items-center gap-3 px-3 py-3">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-line bg-elevated/[0.06] text-content-muted">
        <KeyIcon className="h-4 w-4" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-content">{device.name}</p>
        <p className="mt-0.5 truncate text-[11px] text-content-muted">{meta}</p>
      </div>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onRevoke(device)}
        aria-label={t('devices.revokeAria', { name: device.name })}
        className="text-content-muted hover:bg-red-500/10 hover:text-red-300"
      >
        <TrashIcon />
      </Button>
    </li>
  )
}
