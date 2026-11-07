import { useTranslation } from 'react-i18next'
import type { ProjectDetail } from '../../api/types'
import { formatNumber } from '../../lib/format'
import { agentName } from '../../lib/projects'
import { resolveProjectSkills } from '../../lib/skills'
import { providerKindKey } from '../../lib/providers'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Button } from '../ui/Button'
import { BookIcon, GlobeIcon, PencilIcon } from '../ui/Icons'
import { AgentChips } from './AgentChips'

interface ProjectOverviewProps {
  project: ProjectDetail
  onEdit?: () => void
}

export function ProjectOverview({ project, onEdit }: ProjectOverviewProps): JSX.Element {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  const projectSkills = resolveProjectSkills(project.agents, skills)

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
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
            <span className="rounded-md bg-white/[0.08] px-2 py-0.5">
              {t('project.chatsCount', {
                count: project.conversation_count,
                formattedCount: formatNumber(project.conversation_count),
              })}
            </span>
            <span className="rounded-md bg-white/[0.08] px-2 py-0.5">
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

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <section
          aria-labelledby="project-preset-title"
          className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
        >
          <div className="flex items-center gap-2">
            <BookIcon className="h-4 w-4 text-accent-soft" />
            <h2 id="project-preset-title" className="text-sm font-semibold text-slate-100">
              {t('project.presetTitle')}
            </h2>
          </div>
          <p className="mt-3 text-sm font-medium text-slate-200">{project.preset.name}</p>
          <p className="mt-1 text-xs leading-5 text-slate-400">{project.preset.description}</p>
        </section>

        <section
          aria-labelledby="project-agents-title"
          className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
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
          {project.agent_keys.length > 0 ? (
            <ul className="mt-3 space-y-1 border-t border-white/[0.08] pt-2">
              {project.agent_keys.map((key) => {
                const model = project.agent_models?.[key]
                return (
                  <li key={key} className="flex items-baseline gap-2 text-xs">
                    <span className="w-28 shrink-0 truncate font-medium text-slate-300">
                      {agentName(project.agents, key)}
                    </span>
                    <span className="truncate text-slate-400" title={model}>
                      {model ?? t('project.roleModelDefault')}
                    </span>
                  </li>
                )
              })}
            </ul>
          ) : null}
        </section>

        <section
          aria-labelledby="project-api-title"
          className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
        >
          <div className="flex items-center gap-2">
            <GlobeIcon className="h-4 w-4 text-accent-soft" />
            <h2 id="project-api-title" className="text-sm font-semibold text-slate-100">
              {t('project.apiTitle')}
            </h2>
          </div>
          <p className="mt-3 text-sm font-medium text-slate-200">
            {project.provider?.name ?? t('project.apiDefault')}
          </p>
          <p className="mt-1 text-xs leading-5 text-slate-400">
            {project.provider
              ? t(providerKindKey(project.provider.kind))
              : t('project.apiDefaultHint')}
          </p>
        </section>
      </div>

      <section
        aria-labelledby="project-skills-title"
        className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
      >
        <h2 id="project-skills-title" className="text-sm font-semibold text-slate-100">
          {t('project.skillsTitle')}
        </h2>
        <p className="mt-1 text-xs leading-5 text-slate-400">{t('project.skillsHint')}</p>
        {projectSkills.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">{t('project.skillsEmpty')}</p>
        ) : (
          <ul className="mt-3 flex flex-wrap gap-2">
            {projectSkills.map((skill) => (
              <li
                key={skill.key}
                title={skill.description}
                className="flex items-center gap-1.5 rounded-lg border border-white/[0.14] bg-white/[0.06] px-2.5 py-1.5 text-xs text-slate-300"
              >
                <span className="font-medium text-slate-200">{skill.name}</span>
                {skill.danger !== 'safe' ? (
                  <span className="rounded bg-amber-400/10 px-1.5 py-0.5 text-[10px] text-amber-200">
                    {t('project.skillsConfirm')}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
        {projectSkills.length > 0 ? (
          <p className="mt-2 text-[11px] text-slate-400">
            {t('project.skillsUsedBy', {
              names: Array.from(
                new Set(projectSkills.flatMap((skill) => skill.agentNames)),
              ).join(', '),
            })}
          </p>
        ) : null}
      </section>
    </>
  )
}
