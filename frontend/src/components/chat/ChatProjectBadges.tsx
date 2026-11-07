import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { Agent } from '../../api/types'
import { cn } from '../../lib/cn'
import { agentName } from '../../lib/projects'
import { ChevronDownIcon, FolderIcon, UserIcon } from '../ui/Icons'

interface ChatProjectBadgesProps {
  projectId: string
  projectName: string
  agentKey: string | null
  agents: Agent[]
  catalogAgents: Agent[]
  /** Project accent color (`#rrggbb`) or null for the neutral default. */
  color?: string | null
  disabled?: boolean
  onAgentChange: (key: string) => void
}

export function ChatProjectBadges({
  projectId,
  projectName,
  agentKey,
  agents,
  catalogAgents,
  color = null,
  disabled = false,
  onAgentChange,
}: ChatProjectBadgesProps): JSX.Element {
  const { t } = useTranslation()
  const currentAgent =
    agents.find((agent) => agent.key === agentKey) ??
    catalogAgents.find((agent) => agent.key === agentKey)
  const canSwitch = agents.length > 1 && !disabled
  const hasCurrentOption = agents.some((agent) => agent.key === agentKey)

  return (
    <div className="flex shrink-0 items-center gap-1.5">
      <Link
        to={`/projects/${projectId}`}
        className={cn(
          'inline-flex max-w-[180px] shrink-0 items-center gap-1 rounded-full border bg-accent/[0.08] px-2 py-0.5 text-[10px] transition-colors hover:bg-accent/[0.14] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          color ? 'border-white/[0.18]' : 'border-accent/20',
        )}
        style={
          color
            ? {
                backgroundColor: `${color}14`,
                color,
                borderColor: `${color}40`,
              }
            : undefined
        }
        title={projectName}
      >
        <FolderIcon className="h-3 w-3 shrink-0" />
        <span
          className={cn('truncate', !color && 'text-accent-soft')}
          style={color ? { color } : undefined}
        >
          {projectName}
        </span>
      </Link>

      {agentKey ? (
        canSwitch ? (
          <div className="relative shrink-0">
            <label htmlFor="chat-agent-select" className="sr-only">
              {t('chat.agentAria')}
            </label>
            <select
              id="chat-agent-select"
              value={agentKey}
              onChange={(event) => onAgentChange(event.target.value)}
              disabled={disabled}
              className="h-6 max-w-[170px] appearance-none rounded-full border border-white/[0.16] bg-ink-850 py-0 pl-2 pr-6 text-[10px] text-slate-300 transition-colors hover:border-white/15 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
            >
              {!hasCurrentOption && agentKey ? (
                <option value={agentKey}>{agentName(catalogAgents, agentKey)}</option>
              ) : null}
              {agents.map((agent) => (
                <option key={agent.key} value={agent.key}>
                  {agent.name}
                </option>
              ))}
            </select>
            <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3 w-3 -translate-y-1/2 text-slate-400" />
          </div>
        ) : (
          <span
            className="inline-flex shrink-0 items-center gap-1 rounded-full border border-white/[0.16] bg-white/[0.06] px-2 py-0.5 text-[10px] text-slate-300"
            title={currentAgent?.description ?? agentName(catalogAgents, agentKey)}
          >
            <UserIcon className="h-3 w-3" />
            <span className="max-w-[120px] truncate">
              {currentAgent?.name ?? agentName(catalogAgents, agentKey)}
            </span>
          </span>
        )
      ) : null}
    </div>
  )
}
