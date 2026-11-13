import { useTranslation } from 'react-i18next'
import type { StreamToolEvent } from '../../api/types'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'

export function ToolActivity({ event }: { event: StreamToolEvent }): JSX.Element {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  const skill = skills.find((item) => item.key === event.skill)
  const name = skill?.name ?? event.skill
  const label =
    event.status === 'running'
      ? t('tool.running', { name })
      : event.status === 'ok'
        ? t('tool.done', { name })
        : t('tool.error', { name })
  const isSandbox = event.skill === 'run_python'

  return (
    <div
      role="status"
      aria-live="polite"
      className="mb-2 flex min-w-0 items-center gap-2 rounded-lg border border-line bg-elevated/[0.05] px-2.5 py-1.5 text-xs text-content-muted"
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-1.5 w-1.5 shrink-0 rounded-full',
          event.status === 'running' && 'animate-pulse bg-accent-soft',
          event.status === 'ok' && 'bg-mint',
          event.status === 'error' && 'bg-red-400',
        )}
      />
      <span className="truncate">{label}</span>
      {isSandbox ? (
        <span className="shrink-0 rounded-full border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-content-muted">
          {t('tool.sandbox')}
        </span>
      ) : null}
      {event.status !== 'running' && event.summary ? (
        <span className="truncate text-content-muted">— {event.summary}</span>
      ) : null}
    </div>
  )
}
