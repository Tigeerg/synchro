import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { WorkItem, WorkItemDetail, WorkItemStatus } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon, PencilIcon } from '../ui/Icons'
import { Textarea, controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { WorkItemHoldBadge, WorkItemStatusBadge } from './WorkItemStatusBadge'

/** Allowed status transitions, mirrors the server (docs §2). */
const TRANSITIONS: Record<string, WorkItemStatus[]> = {
  proposed: ['ready'],
  ready: ['in_progress', 'proposed'],
  in_progress: ['review', 'ready', 'accepted'],
  review: ['accepted', 'ready', 'in_progress'],
  accepted: ['ready'],
}

interface WorkItemCardProps {
  projectId: string
  itemId: string
  items: WorkItem[]
  memberLabel: (kind: string | null, ref: string | null) => string
  onEdit: (item: WorkItemDetail) => void
  onChanged: (item: WorkItem) => void
  onClose: () => void
}

/**
 * Task card (Stage A2): goal, expected result, assignee/reviewer, materials,
 * dependencies, result, history, and the owner actions — accept or return for
 * rework with remarks. Fetches its own history from the detail endpoint.
 */
export function WorkItemCard({
  projectId,
  itemId,
  items,
  memberLabel,
  onEdit,
  onChanged,
  onClose,
}: WorkItemCardProps): JSX.Element {
  const { t } = useTranslation()
  const [detail, setDetail] = useState<WorkItemDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reworkOpen, setReworkOpen] = useState(false)
  const [notes, setNotes] = useState('')
  const [target, setTarget] = useState<'ready' | 'in_progress'>('ready')
  const [actionError, setActionError] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        setDetail(await projectWorkspaceApi.getWorkItem(projectId, itemId, signal))
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        setError(toUserMessage(caught))
      } finally {
        setLoading(false)
      }
    },
    [projectId, itemId],
  )

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  async function changeStatus(status: WorkItemStatus): Promise<void> {
    if (busy || !detail || status === detail.status) {
      return
    }
    setBusy(true)
    setActionError(null)
    try {
      const updated = await projectWorkspaceApi.updateWorkItem(projectId, itemId, { status })
      onChanged(updated)
      await load()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function accept(): Promise<void> {
    if (busy) {
      return
    }
    setBusy(true)
    setActionError(null)
    try {
      const updated = await projectWorkspaceApi.acceptWorkItem(projectId, itemId)
      onChanged(updated)
      await load()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function requestChanges(): Promise<void> {
    if (busy) {
      return
    }
    if (!notes.trim()) {
      setActionError(t('project.workspace.plan.card.notesRequired'))
      return
    }
    setBusy(true)
    setActionError(null)
    try {
      const updated = await projectWorkspaceApi.requestChanges(projectId, itemId, {
        notes: notes.trim(),
        to_status: target,
      })
      onChanged(updated)
      setReworkOpen(false)
      setNotes('')
      await load()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  const dependencyTitles = (ids: string[]): string[] =>
    ids.map((id) => items.find((candidate) => candidate.id === id)?.title ?? id)

  const allowed = detail ? TRANSITIONS[detail.status] ?? [] : []
  const canAccept = detail
    ? detail.status === 'review' || detail.status === 'in_progress' || detail.status === 'ready'
    : false

  return (
    <Modal open onClose={onClose} title={detail?.title ?? ''} size="lg">
      {loading && !detail ? (
        <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
          <Spinner size="sm" />
          {t('project.workspace.loading')}
        </div>
      ) : error && !detail ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{t('project.workspace.loadError')}</span>
          <Button variant="secondary" size="sm" onClick={() => void load()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : detail ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <WorkItemStatusBadge status={detail.status} />
            <WorkItemHoldBadge hold={detail.hold} />
          </div>

          {actionError ? (
            <p
              role="alert"
              className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              {actionError}
            </p>
          ) : null}

          {detail.goal ? (
            <div>
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.goal')}
              </p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-content">{detail.goal}</p>
            </div>
          ) : null}

          {detail.expected_result ? (
            <div>
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.expected')}
              </p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-content">
                {detail.expected_result}
              </p>
            </div>
          ) : null}

          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <p className="text-content-muted">
              {t('project.workspace.plan.assignee')}:{' '}
              <span className="text-content">
                {memberLabel(detail.assignee_kind, detail.assignee_ref) ||
                  t('project.workspace.plan.unassigned')}
              </span>
            </p>
            <p className="text-content-muted">
              {t('project.workspace.plan.reviewer')}:{' '}
              <span className="text-content">
                {memberLabel(detail.reviewer_kind, detail.reviewer_ref) ||
                  t('project.workspace.plan.unassigned')}
              </span>
            </p>
          </div>

          {detail.materials.length > 0 ? (
            <div>
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.materials')}
              </p>
              <ul className="mt-1 space-y-0.5">
                {detail.materials.map((material) => (
                  <li key={material.file_id} className="text-sm text-content">
                    {material.name}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {detail.dependencies.length > 0 ? (
            <div>
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.dependencies')}
              </p>
              <ul className="mt-1 space-y-0.5">
                {dependencyTitles(detail.dependencies).map((title, index) => (
                  <li key={`${index}-${title}`} className="text-sm text-content">
                    {title}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {detail.result_summary ? (
            <div>
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.result')}
              </p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-content">
                {detail.result_summary}
              </p>
            </div>
          ) : null}

          <div className="space-y-1.5">
            <label htmlFor="work-item-card-status" className="block text-xs font-medium text-content-muted">
              {t('project.workspace.plan.statusLabel')}
            </label>
            <select
              id="work-item-card-status"
              value={detail.status}
              disabled={busy}
              onChange={(event) => void changeStatus(event.target.value as WorkItemStatus)}
              className={controlClassName}
            >
              <option value={detail.status}>
                {t(`project.workspace.plan.status.${detail.status}`)}
              </option>
              {allowed.map((status) => (
                <option key={status} value={status}>
                  {t(`project.workspace.plan.status.${status}`)}
                </option>
              ))}
            </select>
          </div>

          {reworkOpen ? (
            <div className="space-y-2 rounded-xl border border-line bg-elevated/[0.05] p-3">
              <Textarea
                label={t('project.workspace.plan.card.notesLabel')}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
              <div className="space-y-1.5">
                <label htmlFor="work-item-rework-target" className="block text-xs font-medium text-content-muted">
                  {t('project.workspace.plan.card.reworkTarget')}
                </label>
                <select
                  id="work-item-rework-target"
                  value={target}
                  onChange={(event) => setTarget(event.target.value as 'ready' | 'in_progress')}
                  className={controlClassName}
                >
                  <option value="ready">{t('project.workspace.plan.card.targetReady')}</option>
                  <option value="in_progress">
                    {t('project.workspace.plan.card.targetInProgress')}
                  </option>
                </select>
              </div>
            </div>
          ) : null}

          <section aria-label={t('project.workspace.plan.card.history')}>
            <p className="text-xs font-medium text-content-muted">
              {t('project.workspace.plan.card.history')}
            </p>
            {detail.events.length === 0 ? (
              <p className="mt-1 text-sm text-content-muted">
                {t('project.workspace.plan.card.noHistory')}
              </p>
            ) : (
              <ul className="mt-1 space-y-1">
                {detail.events.map((event) => (
                  <li key={event.id} className="text-xs text-content-muted">
                    <span className="text-content">
                      {event.message ?? event.kind}
                    </span>{' '}
                    · {formatDateTime(event.created_at)}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
            <Button
              variant="ghost"
              size="sm"
              icon={<PencilIcon className="h-4 w-4" />}
              onClick={() => onEdit(detail)}
              disabled={busy}
            >
              {t('project.workspace.plan.card.edit')}
            </Button>
            {canAccept ? (
              <Button
                variant="primary"
                size="sm"
                loading={busy && !reworkOpen}
                onClick={() => void accept()}
              >
                {t('project.workspace.plan.card.accept')}
              </Button>
            ) : null}
            {detail.status === 'review' ? (
              reworkOpen ? (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={busy}
                  onClick={() => void requestChanges()}
                >
                  {t('project.workspace.plan.card.requestChangesTitle')}
                </Button>
              ) : (
                <Button variant="secondary" size="sm" onClick={() => setReworkOpen(true)}>
                  {t('project.workspace.plan.card.requestChanges')}
                </Button>
              )
            ) : null}
          </div>
        </div>
      ) : null}
    </Modal>
  )
}
