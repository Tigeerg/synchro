import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { Agent, Preset, Project, ProviderProfile } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { FolderIcon, GlobeIcon } from '../ui/Icons'
import { AgentChips } from './AgentChips'

interface ProjectCardProps {
  project: Project
  presets: Preset[]
  agents: Agent[]
  providerProfiles: ProviderProfile[]
}

export function ProjectCard({
  project,
  presets,
  agents,
  providerProfiles,
}: ProjectCardProps): JSX.Element {
  const { t } = useTranslation()
  const preset = presets.find((item) => item.key === project.preset_key)
  const provider = providerProfiles.find((item) => item.id === project.provider_profile_id)

  return (
    <Link
      to={`/projects/${project.id}`}
      aria-label={t('projects.openAria', { name: project.name })}
      className="group relative flex min-h-40 flex-col rounded-2xl border border-line bg-elevated/[0.05] p-4 transition-colors hover:border-accent/25 hover:bg-elevated/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent sm:p-5"
    >
      {project.color ? (
        <span
          aria-hidden="true"
          className="absolute inset-x-4 top-0 h-[3px] rounded-b-full"
          style={{ backgroundColor: project.color }}
        />
      ) : null}
      <div className="flex items-start gap-3">
        <div
          className={cn(
            'flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border text-accent-soft',
            !project.color && 'border-accent/15 bg-accent/[0.07]',
          )}
          style={
            project.color
              ? {
                  backgroundColor: `${project.color}14`,
                  borderColor: `${project.color}33`,
                  color: project.color,
                }
              : undefined
          }
        >
          <FolderIcon className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold text-content">{project.name}</h2>
          <p className="mt-0.5 truncate text-[11px] text-content-muted">
            {preset?.name ?? project.preset_key}
          </p>
          <p className="mt-1 inline-flex max-w-full items-center gap-1 rounded bg-elevated/[0.06] px-1.5 py-0.5 text-[10px] text-content-muted">
            <GlobeIcon className="h-3 w-3 shrink-0" />
            <span className="truncate">{provider?.name ?? t('project.apiDefault')}</span>
          </p>
        </div>
        <span className="shrink-0 rounded-lg bg-elevated/[0.08] px-2 py-1 text-[10px] text-content-muted">
          {t('common.chatCount', {
            count: project.conversation_count,
            formattedCount: formatNumber(project.conversation_count),
          })}
        </span>
      </div>

      {project.description ? (
        <p className="mt-3 line-clamp-2 text-sm leading-6 text-content-muted">{project.description}</p>
      ) : null}

      <div className="mt-auto pt-4">
        <AgentChips
          agentKeys={project.agent_keys}
          agents={agents}
          max={4}
          showDefault={false}
        />
      </div>
    </Link>
  )
}
