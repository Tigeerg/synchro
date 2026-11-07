import { useTranslation } from 'react-i18next'
import type { Agent } from '../../api/types'
import { presetRoleOptions } from '../../lib/presetRoles'
import { ChevronDownIcon, SparklesIcon, UserIcon } from '../ui/Icons'

interface ChatPresetBadgesProps {
  presetName: string
  defaultAgentKeys: string[]
  agentKey: string | null
  catalogAgents: Agent[]
  disabled?: boolean
  onAgentChange: (key: string) => void
}

export function ChatPresetBadges({
  presetName,
  defaultAgentKeys,
  agentKey,
  catalogAgents,
  disabled = false,
  onAgentChange,
}: ChatPresetBadgesProps): JSX.Element {
  const { t } = useTranslation()

  // Only roles explicitly selected for this preset are valid in a thematic chat;
  // the backend rejects any other catalog role with 422.
  const selectableAgents = presetRoleOptions(defaultAgentKeys, catalogAgents)
  const currentAgent =
    selectableAgents.find((agent) => agent.key === agentKey) ?? selectableAgents[0] ?? null
  const canSwitch = selectableAgents.length > 1 && !disabled

  return (
    <div className="flex shrink-0 items-center gap-1.5">
      <span
        className="inline-flex max-w-[180px] shrink-0 items-center gap-1 rounded-full border border-mint/20 bg-mint/[0.08] px-2 py-0.5 text-[10px] text-mint-soft"
        title={presetName}
      >
        <SparklesIcon className="h-3 w-3 shrink-0" />
        <span className="truncate">{presetName}</span>
      </span>

      {agentKey ? (
        canSwitch ? (
          <div className="relative shrink-0">
            <label htmlFor="chat-preset-agent-select" className="sr-only">
              {t('chat.agentAria')}
            </label>
            <select
              id="chat-preset-agent-select"
              value={currentAgent?.key ?? ''}
              onChange={(event) => onAgentChange(event.target.value)}
              disabled={disabled}
              className="h-6 max-w-[170px] appearance-none rounded-full border border-line bg-surface-muted py-0 pl-2 pr-6 text-[10px] text-content-muted transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
            >
              {selectableAgents.map((agent) => (
                <option key={agent.key} value={agent.key}>
                  {agent.name}
                </option>
              ))}
            </select>
            <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3 w-3 -translate-y-1/2 text-content-muted" />
          </div>
        ) : (
          <span
            className="inline-flex shrink-0 items-center gap-1 rounded-full border border-line bg-elevated/[0.06] px-2 py-0.5 text-[10px] text-content-muted"
            title={currentAgent?.description ?? agentKey}
          >
            <UserIcon className="h-3 w-3" />
            <span className="max-w-[120px] truncate">{currentAgent?.name ?? agentKey}</span>
          </span>
        )
      ) : null}
    </div>
  )
}
