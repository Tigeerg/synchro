import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'

const STATUS_CLASSES: Record<string, string> = {
  proposed: 'bg-elevated/[0.08] text-content-muted',
  ready: 'bg-sky-500/15 text-sky-200',
  in_progress: 'bg-accent/15 text-accent-soft',
  review: 'bg-amber-500/15 text-amber-200',
  accepted: 'bg-emerald-500/15 text-emerald-200',
}

const HOLD_CLASSES: Record<string, string> = {
  waiting_user: 'bg-amber-500/15 text-amber-200',
  blocked: 'bg-red-500/15 text-red-200',
  error: 'bg-red-500/15 text-red-200',
  cancelled: 'bg-elevated/[0.08] text-content-muted',
}

/** Status pill of one work item (label from `project.workspace.plan.status.*`). */
export function WorkItemStatusBadge({ status }: { status: string }): JSX.Element {
  const { t } = useTranslation()
  return (
    <span
      className={cn(
        'whitespace-nowrap rounded-md px-2 py-0.5 text-[11px] font-medium',
        STATUS_CLASSES[status] ?? 'bg-elevated/[0.08] text-content-muted',
      )}
    >
      {t(`project.workspace.plan.status.${status}`)}
    </span>
  )
}

/** Hold pill; renders nothing for `none`. */
export function WorkItemHoldBadge({ hold }: { hold: string }): JSX.Element | null {
  const { t } = useTranslation()
  if (!hold || hold === 'none') {
    return null
  }
  return (
    <span
      className={cn(
        'whitespace-nowrap rounded-md px-2 py-0.5 text-[11px] font-medium',
        HOLD_CLASSES[hold] ?? 'bg-elevated/[0.08] text-content-muted',
      )}
    >
      {t(`project.workspace.plan.hold.${hold}`)}
    </span>
  )
}
