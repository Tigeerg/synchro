import { useTranslation } from 'react-i18next'
import type { ProjectDetail } from '../../api/types'
import { formatNumber } from '../../lib/format'
import { MAX_PROJECT_INSTRUCTIONS } from '../../lib/constants'
import { providerKindKey } from '../../lib/providers'
import { Button } from '../ui/Button'
import { GlobeIcon, PencilIcon } from '../ui/Icons'
import { ProjectUsageSection } from './ProjectUsageSection'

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
          <h1 className="text-2xl font-semibold tracking-tight text-content">{project.name}</h1>
          {project.description ? (
            <p className="mt-2 max-w-2xl text-sm leading-6 text-content-muted">
              {project.description}
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-content-muted">
            <span className="rounded-md bg-elevated/[0.08] px-2 py-0.5">
              {t('project.chatsCount', {
                count: project.conversation_count,
                formattedCount: formatNumber(project.conversation_count),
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
          aria-labelledby="project-api-title"
          className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
        >
          <div className="flex items-center gap-2">
            <GlobeIcon className="h-4 w-4 text-accent-soft" />
            <h2 id="project-api-title" className="text-sm font-semibold text-content">
              {t('project.apiTitle')}
            </h2>
          </div>
          <p className="mt-3 text-sm font-medium text-content">
            {project.provider?.name ?? t('project.apiDefault')}
          </p>
          <p className="mt-1 text-xs leading-5 text-content-muted">
            {project.provider
              ? t(providerKindKey(project.provider.kind))
              : t('project.apiDefaultHint')}
          </p>
        </section>
      </div>

      {project.instructions ? (
        <section
          aria-labelledby="project-rules-title"
          className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="project-rules-title" className="text-sm font-semibold text-content">
              {t('project.rulesTitle')}
            </h2>
            <span className="text-[11px] tabular-nums text-content-muted">
              {t('project.rulesCounter', {
                current: project.instructions.length,
                max: MAX_PROJECT_INSTRUCTIONS,
              })}
            </span>
          </div>
          <p className="mt-3 line-clamp-6 whitespace-pre-wrap text-sm leading-6 text-content-muted">
            {project.instructions}
          </p>
        </section>
      ) : null}

      <ProjectUsageSection projectId={project.id} />
    </>
  )
}
