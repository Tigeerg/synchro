import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ProjectTeam, TeamMember } from '../../api/types'
import { Button } from '../ui/Button'
import { AlertIcon, RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ProjectTeamSectionProps {
  projectId: string
  onOpenChat?: () => void
}

/**
 * «Команда» of the project workspace (Stage A2): one card per AI role and the
 * owner — responsibility, model, skills, hand-off target, who reviews and how
 * many tasks are active. Human invitations are not implemented, so the footer
 * states that plainly instead of pretending otherwise.
 */
export function ProjectTeamSection({ projectId, onOpenChat }: ProjectTeamSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectTeam | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        setData(await projectWorkspaceApi.team(projectId, signal))
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        setError(toUserMessage(caught))
      } finally {
        setLoading(false)
      }
    },
    [projectId],
  )

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  function kindLabel(member: TeamMember): string {
    return member.kind === 'agent'
      ? t('project.workspace.team.agent')
      : t('project.workspace.team.human')
  }

  return (
    <section aria-labelledby="project-team-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="project-team-title" className="text-sm font-semibold text-content">
          {t('project.workspace.team.title')}
        </h2>
        <div className="flex items-center gap-2">
          {onOpenChat ? (
            <Button variant="ghost" size="sm" onClick={onOpenChat}>
              {t('project.workspace.openChat')}
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="icon"
            aria-label={t('project.workspace.reload')}
            onClick={() => void load()}
          >
            <RefreshIcon className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {loading && !data ? (
        <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
          <Spinner size="sm" />
          {t('project.workspace.loading')}
        </div>
      ) : error && !data ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-2xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{t('project.workspace.loadError')}</span>
          <Button variant="secondary" size="sm" onClick={() => void load()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : !data || data.members.length === 0 ? (
        <div className="rounded-2xl border border-line bg-elevated/[0.05] p-6 text-center">
          <p className="text-sm font-medium text-content">
            {t('project.workspace.team.emptyTitle')}
          </p>
          <p className="mt-1 text-xs text-content-muted">
            {t('project.workspace.team.emptyText')}
          </p>
        </div>
      ) : (
        <>
          <ul className="grid gap-3 sm:grid-cols-2">
            {data.members.map((member) => (
              <li
                key={`${member.kind}-${member.ref}`}
                className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-content">{member.name}</p>
                  <span className="rounded-md bg-elevated/[0.08] px-2 py-0.5 text-[11px] text-content-muted">
                    {kindLabel(member)}
                  </span>
                </div>
                {member.responsibility ? (
                  <p className="mt-2 text-xs leading-5 text-content-muted">
                    <span className="text-content-muted/70">
                      {t('project.workspace.team.responsibility')}:{' '}
                    </span>
                    {member.responsibility}
                  </p>
                ) : null}
                {member.model ? (
                  <p className="mt-1 text-xs text-content-muted">
                    {t('project.workspace.team.model')}: {member.model}
                  </p>
                ) : null}
                <p className="mt-1 text-xs text-content-muted">
                  {t('project.workspace.team.activeItems', { count: member.active_items })}
                </p>
                {member.skills.length > 0 ? (
                  <div className="mt-2">
                    <p className="text-[11px] text-content-muted">
                      {t('project.workspace.team.skills')}
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {member.skills.map((skill) => (
                        <span
                          key={skill}
                          className="rounded-md bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent-soft"
                        >
                          {skill}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 text-[11px] text-content-muted">
                    {t('project.workspace.team.noSkills')}
                  </p>
                )}
                {member.hands_off_to ? (
                  <p className="mt-2 text-xs text-content-muted">
                    {t('project.workspace.team.handsOffTo')}: {member.hands_off_to}
                  </p>
                ) : null}
                {member.reviews ? (
                  <p className="mt-1 text-xs text-content-muted">
                    {t('project.workspace.team.reviews')}: {member.reviews}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
          {!data.human_invites_available ? (
            <p className="text-xs text-content-muted">
              {t('project.workspace.team.invitesNote')}
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}
