import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { ProjectDetail } from '../../api/types'
import { buildProjectMap } from '../../lib/projectMap'
import { useWorkspace } from '../../workspace/WorkspaceContext'

interface ProjectMapSectionProps {
  project: ProjectDetail
}

/**
 * Read-only "Project map" block: applied preset at the top, then the
 * project's roles as cards (model + skills chips), connected by a simple
 * SVG scheme. Responsive — vertical cards on phones, columns on desktop.
 * Fetches nothing itself: it reuses the already-loaded project detail and
 * the workspace role/skill catalogs (owner-scoped, no prompts).
 */
export function ProjectMapSection({ project }: ProjectMapSectionProps): JSX.Element {
  const { t } = useTranslation()
  const { agents, skills } = useWorkspace()

  const map = useMemo(() => buildProjectMap(project, agents, skills), [project, agents, skills])

  return (
    <section aria-labelledby="project-map-title">
      <h2 id="project-map-title" className="text-sm font-semibold text-content">
        {t('projectMap.title')}
      </h2>

      {!map.hasContent ? (
        <EmptyMap />
      ) : (
        <div className="mt-3 flex flex-col gap-3">
          {map.preset ? (
            <>
              <PresetCard
                name={map.preset.name}
                description={map.preset.description}
                defaultRoles={map.roles.length}
              />
              <Connector label={t('projectMap.rolesLabel')} />
            </>
          ) : (
            <NoPresetHint />
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {map.roles.map((role) => (
              <RoleCard
                key={role.key}
                name={role.name}
                description={role.description}
                modelLabel={role.model ?? t('projectMap.roleDefaultModel')}
                skills={role.skills.map((skill) => skill.name)}
                noSkills={t('projectMap.noSkills')}
              />
            ))}
          </div>
        </div>
      )}
    </section>
  )
}

function PresetCard({
  name,
  description,
  defaultRoles,
}: {
  name: string
  description: string
  defaultRoles: number
}): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="mx-auto w-full max-w-md rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <p className="text-[11px] font-medium uppercase tracking-wide text-accent-soft">
        {t('projectMap.presetLabel')}
      </p>
      <p className="mt-1 text-base font-semibold text-content">{name}</p>
      {description ? (
        <p className="mt-1 text-xs leading-5 text-content-muted">{description}</p>
      ) : null}
      <p className="mt-2 text-[11px] text-content-muted">
        {t('projectMap.presetRoles', { count: defaultRoles })}
      </p>
    </div>
  )
}

/** Decorative preset → roles connector. SVG so it scales and is hidden from AT. */
function Connector({ label }: { label: string }): JSX.Element {
  return (
    <div className="flex items-center gap-3 px-1" aria-hidden="true">
      <svg
        className="h-10 w-6 shrink-0 text-accent-soft"
        viewBox="0 0 24 40"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <line x1="12" y1="0" x2="12" y2="26" stroke="currentColor" strokeWidth="2" />
        <path d="M7 26 L12 34 L17 26" stroke="currentColor" strokeWidth="2" fill="none" />
      </svg>
      <span className="text-xs font-medium text-content-muted">{label}</span>
    </div>
  )
}

function RoleCard({
  name,
  description,
  modelLabel,
  skills,
  noSkills,
}: {
  name: string
  description: string
  modelLabel: string
  skills: string[]
  noSkills: string
}): JSX.Element {
  const { t } = useTranslation()
  return (
    <article className="flex flex-col rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <h3 className="text-sm font-semibold text-content">{name}</h3>
      {description ? (
        <p className="mt-1 line-clamp-3 text-xs leading-5 text-content-muted">{description}</p>
      ) : null}

      <div className="mt-3 flex items-start gap-2 text-xs">
        <span className="min-w-0 shrink-0 font-medium text-content-muted">
          {t('projectMap.modelLabel')}
        </span>
        <span className="min-w-0 break-words font-medium text-content">{modelLabel}</span>
      </div>

      {skills.length ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {skills.map((skill) => (
            <span
              key={skill}
              className="inline-flex items-center rounded-full border border-line bg-surface-muted/40 px-2.5 py-0.5 text-[11px] text-content"
            >
              {skill}
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-3 text-[11px] text-content-muted">{noSkills}</p>
      )}
    </article>
  )
}

function NoPresetHint(): JSX.Element {
  const { t } = useTranslation()
  return (
    <p className="max-w-md text-xs leading-5 text-content-muted">
      {t('projectMap.noPresetHint')}
    </p>
  )
}

function EmptyMap(): JSX.Element {
  const { t } = useTranslation()
  return (
    <p className="max-w-md rounded-2xl border border-dashed border-line bg-elevated/[0.05] p-4 text-sm text-content-muted">
      {t('projectMap.empty')}
    </p>
  )
}
