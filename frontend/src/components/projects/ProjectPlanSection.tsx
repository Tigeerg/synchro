import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ProjectMaterial, TeamMember, WorkItem, WorkItemDetail } from '../../api/types'
import { Button } from '../ui/Button'
import { Input, controlClassName } from '../ui/Input'
import { Spinner } from '../ui/Spinner'
import { WorkItemCard } from './WorkItemCard'
import { WorkItemFormDialog } from './WorkItemFormDialog'
import { dependencyLayers } from './ProjectPlanGraph'
import { ProjectPlanTaskRow } from './ProjectPlanTaskRow'

interface ProjectPlanSectionProps {
  projectId: string
  onOpenChat?: () => void
  initialItemId?: string | null
}

const PRIORITIES = { low: 0, normal: 1, high: 2, urgent: 3 }
const STATUSES = ['proposed', 'ready', 'in_progress', 'review', 'accepted']
const byPosition = (a: WorkItem, b: WorkItem): number => a.position - b.position || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id)

export function ProjectPlanSection({ projectId, onOpenChat, initialItemId }: ProjectPlanSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<WorkItem[]>([])
  const [members, setMembers] = useState<TeamMember[]>([])
  const [materials, setMaterials] = useState<ProjectMaterial[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<WorkItem | null>(null)
  const [initialDependencies, setInitialDependencies] = useState<string[]>([])
  const [cardItemId, setCardItemId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [assignee, setAssignee] = useState('')
  const [sort, setSort] = useState('position')
  const [view, setView] = useState<'list' | 'dependencies'>('list')

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const [list, team, groups] = await Promise.all([
        projectWorkspaceApi.listWorkItems(projectId, {}, signal),
        projectWorkspaceApi.team(projectId, signal),
        projectWorkspaceApi.materials(projectId, signal),
      ])
      if (signal?.aborted) return
      setItems(list)
      setMembers(team.members)
      setMaterials([...groups.source, ...groups.working, ...groups.result, ...groups.archive])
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
  useEffect(() => { if (initialItemId) setCardItemId(initialItemId) }, [initialItemId])

  const memberLabel = useCallback((kind: string | null, ref: string | null): string => {
    const member = members.find((candidate) => candidate.kind === kind && candidate.ref === ref)
    return member?.project_title || member?.name || ref || ''
  }, [members])
  const ordered = useMemo(() => [...items].sort(byPosition), [items])
  const visible = useMemo(() => ordered.filter((item) =>
    (!status || item.status === status) &&
    (!assignee || (assignee === 'unassigned' ? !item.assignee_ref : `${item.assignee_kind}:${item.assignee_ref}` === assignee)) &&
    `${item.title} ${item.goal ?? ''} ${item.expected_result ?? ''}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))
    .sort(sort === 'priority' ? (a, b) => PRIORITIES[b.priority ?? 'normal'] - PRIORITIES[a.priority ?? 'normal'] || byPosition(a, b) : byPosition),
  [ordered, search, status, assignee, sort])
  // Build from the whole plan, so filtering never invents independence or changes depth.
  const graph = useMemo(() => dependencyLayers(sort === 'priority'
    ? [...ordered].sort((a, b) => PRIORITIES[b.priority ?? 'normal'] - PRIORITIES[a.priority ?? 'normal'] || byPosition(a, b))
    : ordered), [ordered, sort])
  const visibleIds = new Set(visible.map((item) => item.id))
  const upsert = useCallback((saved: WorkItem): void => {
    setItems((current) => current.some((item) => item.id === saved.id)
      ? current.map((item) => item.id === saved.id ? saved : item) : [...current, saved])
  }, [])

  function create(dependency?: string): void {
    setCardItemId(null)
    setEditing(null)
    setInitialDependencies(dependency ? [dependency] : [])
    setFormOpen(true)
  }
  function edit(detail: WorkItemDetail): void {
    setEditing(detail)
    setCardItemId(null)
    setFormOpen(true)
  }
  async function move(item: WorkItem, direction: -1 | 1): Promise<void> {
    if (busy) return
    const neighbor = ordered[ordered.findIndex((candidate) => candidate.id === item.id) + direction]
    if (!neighbor) return
    setBusy(true)
    setError(null)
    try {
      // Two separate writes, not a transaction. Reload after a partial failure.
      const next = neighbor.position === item.position ? item.position + direction : neighbor.position
      upsert(await projectWorkspaceApi.updateWorkItem(projectId, item.id, { position: next }))
      upsert(await projectWorkspaceApi.updateWorkItem(projectId, neighbor.id, { position: item.position }))
    } catch (caught) {
      const message = toUserMessage(caught)
      await load()
      setError(message)
    } finally { setBusy(false) }
  }
  const row = (item: WorkItem, reorder = false): JSX.Element => (
    <ProjectPlanTaskRow item={item} items={items} assignee={memberLabel(item.assignee_kind, item.assignee_ref)}
      onOpen={setCardItemId} onFollowing={create} busy={busy}
      onMove={reorder ? (direction) => void move(item, direction) : undefined}
      first={ordered[0]?.id === item.id} last={ordered[ordered.length - 1]?.id === item.id} />
  )

  return (
    <section aria-labelledby="project-plan-title" className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="project-plan-title" className="text-lg font-semibold text-content">{t('project.workspace.plan.title')}</h2>
        <div className="flex flex-wrap gap-2">
          {onOpenChat ? <Button variant="ghost" size="sm" onClick={onOpenChat}>{t('project.workspace.openChat')}</Button> : null}
          <Button variant="ghost" size="sm" disabled={loading || busy} onClick={() => void load()}>{t('project.workspace.reload')}</Button>
          <Button variant="primary" size="sm" onClick={() => create()}>{t('project.workspace.plan.create')}</Button>
        </div>
      </div>
      <div className="grid items-end gap-3 rounded-2xl border border-line bg-surface/40 p-3 sm:grid-cols-2 xl:grid-cols-4">
        <Input label={t('project.workspace.redesign.searchTasks')} type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
        <label className="space-y-1.5 text-sm text-content"><span>{t('project.workspace.plan.statusLabel')}</span>
          <select className={controlClassName} value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">{t('project.workspace.redesign.allStatuses')}</option>
            {STATUSES.map((value) => <option key={value} value={value}>{t(`project.workspace.plan.status.${value}`)}</option>)}
          </select>
        </label>
        <label className="space-y-1.5 text-sm text-content"><span>{t('project.workspace.plan.assignee')}</span>
          <select className={controlClassName} value={assignee} onChange={(event) => setAssignee(event.target.value)}>
            <option value="">{t('project.workspace.redesign.allAssignees')}</option>
            <option value="unassigned">{t('project.workspace.plan.unassigned')}</option>
            {members.map((member) => <option key={`${member.kind}:${member.ref}`} value={`${member.kind}:${member.ref}`}>{member.project_title || member.name}</option>)}
          </select>
        </label>
        <label className="space-y-1.5 text-sm text-content"><span>{t('project.workspace.redesign.sortTasks')}</span>
          <select className={controlClassName} value={sort} onChange={(event) => setSort(event.target.value)}>
            <option value="position">{t('project.workspace.redesign.planOrder')}</option>
            <option value="priority">{t('project.workspace.redesign.priority')}</option>
          </select>
        </label>
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label={t('project.workspace.redesign.planView')}>
        {(['list', 'dependencies'] as const).map((value) => <Button key={value} size="sm" variant={view === value ? 'secondary' : 'ghost'}
          aria-pressed={view === value} onClick={() => setView(value)}>{t(`project.workspace.redesign.view_${value}`)}</Button>)}
      </div>
      {error ? <p role="alert" className="rounded-xl border border-red-500/30 p-3 text-sm text-content">{error}</p> : null}
      {loading ? <div role="status" className="flex items-center gap-2 text-content-muted"><Spinner size="sm" />{t('project.workspace.loading')}</div> : null}
      {!loading && items.length === 0 ? <div className="rounded-2xl border border-dashed border-line p-8 text-center">
        <p className="text-content">{t('project.workspace.plan.emptyTitle')}</p>
        <p className="mt-2 text-sm text-content-muted">{t('project.workspace.plan.emptyText')}</p>
      </div> : items.length > 0 && visible.length === 0 ? <p className="p-6 text-content-muted">{t('project.workspace.redesign.noMatchingTasks')}</p> : view === 'list' ? (
        <ul className="space-y-3">{visible.map((item) => <li key={item.id}>{row(item, sort === 'position' && !search && !status && !assignee)}</li>)}</ul>
      ) : (
        <div className="space-y-3">
          <p className="rounded-xl border border-line p-3 text-sm text-content-muted">{t('project.workspace.redesign.parallelHint')}</p>
          <div className="flex min-w-0 gap-4 overflow-x-auto pb-3">
            {graph.layers.map((layer, index) => <section key={index} className="w-80 shrink-0 space-y-3" aria-label={t('project.workspace.redesign.dependencyLayer', { number: index + 1 })}>
              <h3 className="text-sm font-semibold text-content">{t('project.workspace.redesign.dependencyLayer', { number: index + 1 })}</h3>
              {layer.filter((item) => visibleIds.has(item.id)).map((item) => <div key={item.id}>{row(item)}</div>)}
            </section>)}
          </div>
          {graph.unresolved.length > 0 ? <section className="space-y-3"><h3 className="text-sm text-content-muted">{t('project.workspace.redesign.unresolvedDependencies')}</h3>
            {graph.unresolved.filter((item) => visibleIds.has(item.id)).map((item) => <div key={item.id}>{row(item)}</div>)}
          </section> : null}
        </div>
      )}
      <WorkItemFormDialog open={formOpen} projectId={projectId} item={editing} members={members} materials={materials}
        items={items} initialDependencies={initialDependencies} onSaved={upsert} onClose={() => setFormOpen(false)} />
      {cardItemId ? <WorkItemCard key={cardItemId} projectId={projectId} itemId={cardItemId} items={items} memberLabel={memberLabel}
        onEdit={edit} onChanged={upsert} onClose={() => setCardItemId(null)} onOpenItem={setCardItemId} onAddFollowing={create} /> : null}
    </section>
  )
}
