import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type {
  ProjectMaterial,
  TeamMember,
  WorkItem,
  WorkItemDetail,
  WorkItemStatus,
} from '../../api/types'
import { Button } from '../ui/Button'
import { AlertIcon, PlusIcon, RefreshIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'
import { Spinner } from '../ui/Spinner'
import { WorkItemCard } from './WorkItemCard'
import { WorkItemFormDialog } from './WorkItemFormDialog'
import { WorkItemHoldBadge, WorkItemStatusBadge } from './WorkItemStatusBadge'

interface ProjectPlanSectionProps {
  projectId: string
  onOpenChat?: () => void
}

/** Allowed status transitions, mirrors the server (docs §2). */
const TRANSITIONS: Record<string, WorkItemStatus[]> = {
  proposed: ['ready'],
  ready: ['in_progress', 'proposed'],
  in_progress: ['review', 'ready', 'accepted'],
  review: ['accepted', 'ready', 'in_progress'],
  accepted: ['ready'],
}

function byPosition(left: WorkItem, right: WorkItem): number {
  return left.position - right.position || left.created_at.localeCompare(right.created_at)
}

/**
 * «План» of the project workspace (Stage A2): the task list is the main view.
 * Create/edit in a modal, a card with goal, expected result, assignee,
 * reviewer, materials, dependencies, result and history, and the owner
 * accept / return-for-rework actions.
 */
export function ProjectPlanSection({ projectId, onOpenChat }: ProjectPlanSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<WorkItem[]>([])
  const [members, setMembers] = useState<TeamMember[]>([])
  const [materials, setMaterials] = useState<ProjectMaterial[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<WorkItem | null>(null)
  const [cardItemId, setCardItemId] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        const [list, team, materialGroups] = await Promise.all([
          projectWorkspaceApi.listWorkItems(projectId, {}, signal),
          projectWorkspaceApi.team(projectId, signal),
          projectWorkspaceApi.materials(projectId, signal),
        ])
        setItems(list)
        setMembers(team.members)
        setMaterials([
          ...materialGroups.source,
          ...materialGroups.working,
          ...materialGroups.result,
          ...materialGroups.archive,
        ])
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

  const memberLabel = useCallback(
    (kind: string | null, ref: string | null): string => {
      if (!kind || !ref) {
        return ''
      }
      return members.find((member) => member.kind === kind && member.ref === ref)?.name ?? ref
    },
    [members],
  )

  const sorted = useMemo(() => [...items].sort(byPosition), [items])

  function upsert(saved: WorkItem): void {
    setItems((current) => {
      const index = current.findIndex((item) => item.id === saved.id)
      if (index === -1) {
        return [...current, saved]
      }
      const copy = [...current]
      copy[index] = saved
      return copy
    })
  }

  async function changeStatus(item: WorkItem, status: WorkItemStatus): Promise<void> {
    if (status === item.status) {
      return
    }
    setActionError(null)
    try {
      upsert(await projectWorkspaceApi.updateWorkItem(projectId, item.id, { status }))
    } catch (caught) {
      setActionError(toUserMessage(caught))
    }
  }

  function openCreate(): void {
    setEditing(null)
    setFormOpen(true)
  }

  function openEdit(detail: WorkItemDetail): void {
    setEditing(detail)
    setCardItemId(null)
    setFormOpen(true)
  }

  return (
    <section aria-labelledby="project-plan-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="project-plan-title" className="text-sm font-semibold text-content">
          {t('project.workspace.plan.title')}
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
          <Button
            variant="primary"
            size="sm"
            icon={<PlusIcon className="h-4 w-4" />}
            onClick={openCreate}
          >
            {t('project.workspace.plan.create')}
          </Button>
        </div>
      </div>

      {actionError ? (
        <p
          role="alert"
          className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {actionError}
        </p>
      ) : null}

      {loading && items.length === 0 ? (
        <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
          <Spinner size="sm" />
          {t('project.workspace.loading')}
        </div>
      ) : error && items.length === 0 ? (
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
      ) : sorted.length === 0 ? (
        <div className="rounded-2xl border border-line bg-elevated/[0.05] p-6 text-center">
          <p className="text-sm font-medium text-content">
            {t('project.workspace.plan.emptyTitle')}
          </p>
          <p className="mt-1 text-xs text-content-muted">
            {t('project.workspace.plan.emptyText')}
          </p>
        </div>
      ) : (
        <ul className="space-y-2">
          {sorted.map((item) => {
            const allowed = TRANSITIONS[item.status] ?? []
            return (
              <li
                key={item.id}
                className="rounded-2xl border border-line bg-elevated/[0.05] p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setCardItemId(item.id)}
                    aria-label={t('project.workspace.plan.openCard', { title: item.title })}
                    className="min-w-0 flex-1 truncate text-left text-sm font-medium text-content hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {item.title}
                  </button>
                  <WorkItemStatusBadge status={item.status} />
                  <WorkItemHoldBadge hold={item.hold} />
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-content-muted">
                  <span>
                    {t('project.workspace.plan.assignee')}:{' '}
                    {memberLabel(item.assignee_kind, item.assignee_ref) ||
                      t('project.workspace.plan.unassigned')}
                  </span>
                  {item.dependencies.length > 0 ? (
                    <span>
                      {t('project.workspace.plan.dependencies', {
                        count: item.dependencies.length,
                      })}
                    </span>
                  ) : null}
                  {allowed.length > 0 ? (
                    <label className="ml-auto flex items-center gap-1.5">
                      <span className="sr-only">
                        {t('project.workspace.plan.statusLabel')}: {item.title}
                      </span>
                      <select
                        aria-label={`${t('project.workspace.plan.statusLabel')}: ${item.title}`}
                        value={item.status}
                        onChange={(event) =>
                          void changeStatus(item, event.target.value as WorkItemStatus)
                        }
                        className={`${controlClassName} h-8 w-auto px-2 py-0 text-xs`}
                      >
                        <option value={item.status}>
                          {t(`project.workspace.plan.status.${item.status}`)}
                        </option>
                        {allowed.map((status) => (
                          <option key={status} value={status}>
                            {t(`project.workspace.plan.status.${status}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}
                </div>
              </li>
            )
          })}
        </ul>
      )}

      <WorkItemFormDialog
        open={formOpen}
        projectId={projectId}
        item={editing}
        members={members}
        materials={materials}
        items={items}
        onSaved={upsert}
        onClose={() => setFormOpen(false)}
      />

      {cardItemId ? (
        <WorkItemCard
          projectId={projectId}
          itemId={cardItemId}
          items={items}
          memberLabel={memberLabel}
          onEdit={openEdit}
          onChanged={upsert}
          onClose={() => setCardItemId(null)}
        />
      ) : null}
    </section>
  )
}
