import { useTranslation } from 'react-i18next'
import type { ExtractStatus } from '../../api/types'
import { extractStatusKey } from '../../lib/extract'

interface ExtractStatusBadgeProps {
  status: ExtractStatus
}

const toneClasses: Record<ExtractStatus, string> = {
  pending: 'border-blue-400/25 bg-blue-400/10 text-blue-300',
  ready: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-300',
  failed: 'border-red-500/25 bg-red-500/10 text-red-300',
  unsupported: 'border-line bg-elevated/[0.06] text-content-muted',
}

export function ExtractStatusBadge({ status }: ExtractStatusBadgeProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${toneClasses[status]}`}
    >
      {status === 'pending' ? (
        <span aria-hidden="true">
          <span className={`inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-blue-400`} />
        </span>
      ) : null}
      {t(extractStatusKey(status))}
    </span>
  )
}