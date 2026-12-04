import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { OverviewItem, ProjectWorkspaceOverview } from '../../api/types'
import { Button } from '../ui/Button'
import { AlertIcon, RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ProjectWorkspaceOverviewSectionProps {
  projectId: string
  /** Send the owner to the project chat when the feature is on. */
  onOpenChat?: () => void
}

/**
 * «Обзор» of the project workspace (Stage A2). Fully derived from
 * `GET /projects/{id}/workspace/overview`: what happens now, what comes next,
 * what waits for the owner, blockers, the current stage and the latest
 * decisions/results. Nothing here is written by hand.
 */
export function ProjectWorkspaceOverviewSection({
  projectId,
  onOpenChat,
}: ProjectWorkspaceOverviewSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectWorkspaceOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        setData(await projectWorkspaceApi.overview(projectId, signal))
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

  if (loading && !data) {
    return (
      <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
        <Spinner size="sm" />
        {t('project.workspace.loading')}
      </div>
    )
  }

  if (error && !data) {
    return (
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
    )
  }

  if (!data) {
    return <></>
  }

  const columns: Array<{ id: string; label: string; items: OverviewItem[] }> = [
    { id: 'now', label: t('project.workspace.overview.now'), items: data.now },
    { id: 'next', label: t('project.workspace.overview.next'), items: data.next },
    {
      id: 'needs_decision',
      label: t('project.workspace.overview.needsDecision'),
      items: data.needs_decision,
    },
    { id: 'blocked', label: t('project.workspace.overview.blocked'), items: data.blocked },
  ]

  return (
    <section aria-labelledby="project-workspace-overview-title" className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2
            id="project-workspace-overview-title"
            className="text-sm font-semibold text-content"
          >
            {t('project.workspace.overview.title')}
          </h2>
          <p className="mt-1 text-xs text-content-muted">
            {t('project.workspace.overview.goalLabel')}:{' '}
            {data.goal ?? t('project.workspace.overview.noGoal')}
          </p>
        </div>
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

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {columns.map((column) => (
          <section
            key={column.id}
            aria-label={column.label}
            className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
              {column.label}
            </h3>
            {column.items.length === 0 ? (
              <p className="mt-2 text-sm text-content-muted">
                {t('project.workspace.overview.none')}
              </p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {column.items.map((item) => (
                  <li key={item.id} className="text-sm text-content">
                    {item.title}
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>

      <p className="text-xs text-content-muted">
        {t('project.workspace.overview.stage', { stage: data.stage, total: data.total })}
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <section
          aria-label={t('project.workspace.overview.lastDecisions')}
          className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
        >
          <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
            {t('project.workspace.overview.lastDecisions')}
          </h3>
          {data.last_decisions.length === 0 ? (
            <p className="mt-2 text-sm text-content-muted">
              {t('project.workspace.overview.none')}
            </p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {data.last_decisions.map((entry, index) => (
                <li key={`${index}-${entry}`} className="text-sm text-content">
                  {entry}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section
          aria-label={t('project.workspace.overview.lastResults')}
          className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
        >
          <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
            {t('project.workspace.overview.lastResults')}
          </h3>
          {data.last_results.length === 0 ? (
            <p className="mt-2 text-sm text-content-muted">
              {t('project.workspace.overview.none')}
            </p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {data.last_results.map((entry, index) => (
                <li key={`${index}-${entry}`} className="text-sm text-content">
                  {entry}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </section>
  )
}
