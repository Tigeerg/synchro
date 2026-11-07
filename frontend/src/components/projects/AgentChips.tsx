import { useTranslation } from 'react-i18next'
import type { Agent } from '../../api/types'
import { cn } from '../../lib/cn'
import { agentName } from '../../lib/projects'

interface AgentChipsProps {
  agentKeys: string[]
  agents: Agent[]
  defaultKey?: string | null
  max?: number
  showDefault?: boolean
  className?: string
}

export function AgentChips({
  agentKeys,
  agents,
  defaultKey,
  max,
  showDefault = true,
  className,
}: AgentChipsProps): JSX.Element {
  const { t } = useTranslation()
  const visibleKeys = typeof max === 'number' ? agentKeys.slice(0, max) : agentKeys
  const hiddenCount = agentKeys.length - visibleKeys.length

  return (
    <div className={cn('flex flex-wrap items-center gap-1.5', className)}>
      {visibleKeys.map((key) => {
        const agent = agents.find((item) => item.key === key)
        const isDefault = showDefault && defaultKey === key
        return (
          <span
            key={key}
            title={agent?.description ?? key}
            className={cn(
              'inline-flex max-w-full items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px]',
              isDefault
                ? 'border-accent/25 bg-accent/10 text-accent-soft'
                : 'border-line bg-elevated/[0.06] text-content-muted',
            )}
          >
            <span className="truncate">{agentName(agents, key)}</span>
            {isDefault ? (
              <span className="shrink-0 text-[9px] uppercase tracking-wide opacity-80">
                {t('projects.defaultBadge')}
              </span>
            ) : null}
          </span>
        )
      })}
      {hiddenCount > 0 ? (
        <span className="text-[10px] text-content-muted">+{hiddenCount}</span>
      ) : null}
    </div>
  )
}
