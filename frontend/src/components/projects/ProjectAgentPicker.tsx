import { useTranslation } from 'react-i18next'
import type { Agent } from '../../api/types'
import { cn } from '../../lib/cn'
import { agentName } from '../../lib/projects'
import { controlClassName } from '../ui/Input'

interface ProjectAgentPickerProps {
  agents: Agent[]
  selectedAgentKeys: string[]
  defaultAgentKey: string
  idPrefix: string
  onToggle: (key: string) => void
  onDefaultChange: (key: string) => void
}

export function ProjectAgentPicker({
  agents,
  selectedAgentKeys,
  defaultAgentKey,
  idPrefix,
  onToggle,
  onDefaultChange,
}: ProjectAgentPickerProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium text-slate-200">
          {t('projects.create.agentsLabel')}
        </legend>
        <p className="text-xs text-slate-500">{t('projects.create.agentsHint')}</p>
        <div className="grid max-h-52 gap-1.5 overflow-y-auto rounded-xl border border-white/[0.06] bg-ink-950/40 p-2 sm:grid-cols-2">
          {agents.map((agent) => {
            const checked = selectedAgentKeys.includes(agent.key)
            return (
              <label
                key={agent.key}
                title={agent.description}
                className={cn(
                  'flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm transition-colors focus-within:ring-2 focus-within:ring-accent',
                  checked ? 'bg-accent/[0.08] text-slate-100' : 'text-slate-300 hover:bg-white/5',
                )}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => onToggle(agent.key)}
                  disabled={checked && selectedAgentKeys.length === 1}
                  className="h-4 w-4 shrink-0 rounded border-white/20 bg-ink-900 accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
                <span className="truncate">{agent.name}</span>
              </label>
            )
          })}
        </div>
      </fieldset>

      <div className="space-y-1.5">
        <label htmlFor={`${idPrefix}-default`} className="block text-sm font-medium text-slate-200">
          {t('projects.create.defaultAgentLabel')}
        </label>
        <select
          id={`${idPrefix}-default`}
          value={defaultAgentKey}
          onChange={(event) => onDefaultChange(event.target.value)}
          className={cn(controlClassName, 'h-11 py-0')}
          disabled={selectedAgentKeys.length === 0}
        >
          {selectedAgentKeys.map((key) => (
            <option key={key} value={key}>
              {agentName(agents, key)}
            </option>
          ))}
        </select>
        <p className="text-xs text-slate-500">{t('projects.create.defaultAgentHint')}</p>
      </div>
    </>
  )
}
