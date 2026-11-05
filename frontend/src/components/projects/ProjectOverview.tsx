import { useTranslation } from 'react-i18next'
import type { ProjectDetail } from '../../api/types'
import { formatNumber } from '../../lib/format'
import { Button } from '../ui/Button'
import { BookIcon, PencilIcon } from '../ui/Icons'
import { AgentChips } from './AgentChips'

interface ProjectOverviewProps {
  project: ProjectDetail
  onEdit?: () => void
}

export function ProjectOverview({ project, onEdit }: ProjectOverviewProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-50">{project.name}</h1>
          {project.description ? (
            <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
              {project.description}
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
            <span className="rounded-md bg-white/[0.04] px-2 py-0.5">
              {t('project.chatsCount', {
                count: project.conversation_count,
                formattedCount: formatNumber(project.conversation_count),
              })}
            </span>
            <span className="rounded-md bg-white/[0.04] px-2 py-0.5">
              {t('project.agentsCount', {
                count: project.agents.length,
                formattedCount: formatNumber(project.agents.length),
              })}
            </span>
          </div>
        </div>
        {onEdit ? (
          <Button
            variant="secondary"
            size="sm"
            onClick={onEdit}
            icon={<PencilIcon className="h-4 w-4" />}
          >
            {t('project.edit')}
          </Button>
        ) : null}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <section
          aria-labelledby="project-preset-title"
          className="rounded-2xl border border-white/[0.07] bg-white/[0.02] p-5"
        >
          <div className="flex items-center gap-2">
            <BookIcon className="h-4 w-4 text-accent-soft" />
            <h2 id="project-preset-title" className="text-sm font-semibold text-slate-100">
              {t('project.presetTitle')}
            </h2>
          </div>
          <p className="mt-3 text-sm font-medium text-slate-200">{project.preset.name}</p>
          <p className="mt-1 text-xs leading-5 text-slate-500">{project.preset.description}</p>
        </section>

        <section
          aria-labelledby="project-agents-title"
          className="rounded-2xl border border-white/[0.07] bg-white/[0.02] p-5"
        >
          <h2 id="project-agents-title" className="text-sm font-semibold text-slate-100">
            {t('project.agentsTitle')}
          </h2>
          <AgentChips
            className="mt-3"
            agentKeys={project.agent_keys}
            agents={project.agents}
            defaultKey={project.default_agent_key}
          />
        </section>
      </div>
    </>
  )
}
