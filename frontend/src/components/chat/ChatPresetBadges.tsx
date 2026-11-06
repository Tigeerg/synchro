import { useTranslation } from 'react-i18next'
import type { Agent } from '../../api/types'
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

  const presetAgents = defaultAgentKeys.flatMap((key) => {
    const agent = catalogAgents.find((item) => item.key === key)
    return agent ? [agent] : []
  })
  const otherAgents = catalogAgents.filter((agent) => !defaultAgentKeys.includes(agent.key))
  // The backend accepts any role from the catalog for a thematic chat; the
  // preset defaults are listed first because they are the recommended roles.
  const selectableAgents = [...presetAgents, ...otherAgents]
  const currentAgent =
    catalogAgents.find((agent) => agent.key === agentKey) ?? presetAgents[0] ?? null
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
              value={agentKey}
              onChange={(event) => onAgentChange(event.target.value)}
              disabled={disabled}
              className="h-6 max-w-[170px] appearance-none rounded-full border border-white/[0.08] bg-ink-850 py-0 pl-2 pr-6 text-[10px] text-slate-300 transition-colors hover:border-white/15 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
            >
              {!selectableAgents.some((agent) => agent.key === agentKey) ? (
                <option value={agentKey}>
                  {catalogAgents.find((agent) => agent.key === agentKey)?.name ?? agentKey}
                </option>
              ) : null}
              {selectableAgents.map((agent) => (
                <option key={agent.key} value={agent.key}>
                  {agent.name}
                </option>
              ))}
            </select>
            <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3 w-3 -translate-y-1/2 text-slate-500" />
          </div>
        ) : (
          <span
            className="inline-flex shrink-0 items-center gap-1 rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-300"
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
