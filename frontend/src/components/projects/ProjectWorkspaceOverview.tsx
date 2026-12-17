import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ProjectWorkspaceOverview, WorkItem } from '../../api/types'
import { Button } from '../ui/Button'
import { RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { WorkItemHoldBadge, WorkItemStatusBadge } from './WorkItemStatusBadge'

interface Props {
  projectId: string
  onOpenChat?: () => void
  onOpenTask?: (id: string) => void
  onOpenPlan?: () => void
}

/** A dashboard is a set of entry points into work, not another copy of its plan. */
export function ProjectWorkspaceOverviewSection({ projectId, onOpenChat, onOpenTask, onOpenPlan }: Props): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectWorkspaceOverview | null>(null)
  const [items, setItems] = useState<WorkItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true)
    setError(null)
    try {
      const [overview, tasks] = await Promise.all([
        projectWorkspaceApi.overview(projectId, signal),
        projectWorkspaceApi.listWorkItems(projectId, {}, signal),
      ])
      if (signal?.aborted) return
      setData(overview)
      setItems(tasks)
    } catch (caught) {
      if (!isAbortError(caught)) setError(toUserMessage(caught))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [projectId])
  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  if (loading && !data) return <div className="flex items-center gap-2 py-8"><Spinner size="sm" />{t('project.workspace.loading')}</div>
  if (!data) return <div role="alert" className="text-sm text-danger">{error}<Button onClick={() => void load()}>{t('common.retry')}</Button></div>

  const accepted = new Set(items.filter((item) => item.status === 'accepted').map((item) => item.id))
  const unfinished = items.filter((item) => item.status !== 'accepted' && item.hold !== 'cancelled')
  const ready = (item: WorkItem): boolean => item.dependencies.every((id) => accepted.has(id))
  // A task belongs to exactly one dashboard lane.
  const decision = unfinished.filter((item) => item.hold === 'waiting_user' || item.status === 'review')
  const decisionIds = new Set(decision.map((item) => item.id))
  const now = unfinished.filter((item) => !decisionIds.has(item.id) && item.status === 'in_progress' && item.hold === 'none')
  const next = unfinished.filter((item) => item.status === 'ready' && item.hold === 'none' && ready(item))
  const blocked = unfinished.filter((item) => !decisionIds.has(item.id) && (item.hold === 'blocked' || item.hold === 'error'))
  const waiting = unfinished.filter((item) => !decisionIds.has(item.id) && item.hold === 'none' && !ready(item))
  const firstProposal = unfinished.find((item) => item.status === 'proposed' && item.hold === 'none' && ready(item))
  const groups = [
    { id: 'now', items: now, title: 'doing', hint: 'doingHint', empty: 'doingEmpty' },
    { id: 'next', items: next, title: 'readyNext', hint: 'readyNextHint', empty: 'readyNextEmpty' },
    { id: 'decision', items: decision, title: 'yourDecisions', hint: 'yourDecisionsHint', empty: 'decisionsEmpty' },
  ]

  return <section aria-labelledby="project-workspace-overview-title" className="space-y-6">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 id="project-workspace-overview-title" className="text-lg font-semibold text-content">{t('project.workspace.overview.title')}</h2>
        <p className="mt-1 text-sm leading-6 text-content-muted">{data.goal || t('project.workspace.overview.noGoal')}</p>
      </div>
      <div className="flex gap-2">
        {onOpenChat ? <Button variant="secondary" onClick={onOpenChat}>{t('project.workspace.redesign.discussions')}</Button> : null}
        <Button variant="ghost" size="icon" aria-label={t('project.workspace.reload')} onClick={() => void load()}><RefreshIcon /></Button>
      </div>
    </div>
    {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
    <div className="rounded-2xl border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium text-content">{t('project.workspace.redesign.acceptedProgress', { accepted: accepted.size, total: items.length })}</p>
          <p className="mt-1 text-xs text-content-muted">{t('project.workspace.redesign.progressHint')}</p>
        </div>
        <Button variant="secondary" onClick={onOpenPlan}>{t('project.workspace.redesign.openFullPlan')}</Button>
      </div>
      <div role="progressbar" aria-label={t('project.workspace.redesign.progressLabel')} aria-valuemin={0} aria-valuemax={items.length || 1} aria-valuenow={accepted.size} className="mt-4 h-2 overflow-hidden rounded-full bg-elevated/10">
        <div className="h-full rounded-full bg-accent" style={{ width: `${items.length ? accepted.size / items.length * 100 : 0}%` }} />
      </div>
    </div>
    {firstProposal && now.length === 0 && next.length === 0 ? <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-accent/30 bg-accent/5 p-5">
      <div><h3 className="font-medium text-content">{t('project.workspace.redesign.startHere')}</h3><p className="mt-1 text-sm text-content-muted">{t('project.workspace.redesign.proposalHint')}</p></div>
      <Button variant="primary" onClick={() => onOpenTask?.(firstProposal.id)}>{firstProposal.title}</Button>
    </div> : null}
    <div className="grid items-start gap-4 md:grid-cols-3">
      {groups.map((group) => <section key={group.id} className="rounded-2xl border border-line bg-surface p-5">
        <h3 className="font-semibold text-content">{t(`project.workspace.redesign.${group.title}`)} <span className="ml-2 text-content-muted">{group.items.length}</span></h3>
        <p className="mt-1 min-h-10 text-xs leading-5 text-content-muted">{t(`project.workspace.redesign.${group.hint}`)}</p>
        {group.items.length === 0 ? <p className="mt-4 text-sm text-content-muted">{t(`project.workspace.redesign.${group.empty}`)}</p> : <ul className="mt-4 space-y-2">
          {group.items.map((item) => <li key={item.id}><button type="button" onClick={() => onOpenTask?.(item.id)} className="w-full rounded-xl border border-line p-3 text-left transition-colors hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
            <span className="block text-sm font-medium text-content">{item.title}</span>
            <span className="mt-2 flex items-center justify-between gap-2"><WorkItemStatusBadge status={item.status} /><span className="text-xs text-accent">{t('project.workspace.redesign.openTask')}</span></span>
          </button></li>)}
        </ul>}
      </section>)}
    </div>
    {blocked.length ? <section className="rounded-2xl border border-line bg-surface p-5">
      <h3 className="font-medium text-content">{t('project.workspace.redesign.waitingDependencies', { count: blocked.length })}</h3>
      <ul className="mt-3 flex flex-wrap gap-2">{blocked.map((item) => <li key={item.id}><Button variant="secondary" size="sm" onClick={() => onOpenTask?.(item.id)}>{item.title}<WorkItemHoldBadge hold={item.hold} /></Button></li>)}</ul>
    </section> : null}
    {waiting.length ? <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line p-4">
      <p className="text-sm text-content-muted">{t('project.workspace.redesign.waitingPrerequisites', { count: waiting.length })}</p>
      <Button variant="ghost" size="sm" onClick={onOpenPlan}>{t('project.workspace.redesign.openFullPlan')}</Button>
    </div> : null}
    <section className="rounded-2xl border border-line bg-surface p-5">
      <h3 className="font-medium text-content">{t('project.workspace.overview.lastResults')}</h3>
      {data.last_results.length ? <ul className="mt-3 space-y-2 text-sm text-content-muted">{data.last_results.map((entry, index) => <li key={index}>{entry}</li>)}</ul> : <p className="mt-2 text-sm text-content-muted">{t('project.workspace.redesign.noAcceptedResults')}</p>}
    </section>
  </section>
}
