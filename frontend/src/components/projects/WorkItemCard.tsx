import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { agentRunsApi, projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { WorkItem, WorkItemDetail, WorkItemStatus } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon, PencilIcon, PlayIcon, StopIcon } from '../ui/Icons'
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

/** A task can be run by an AI role from these statuses (Stage A3). */
const RUNNABLE_STATUSES: WorkItemStatus[] = ['ready', 'in_progress']
/** How often a work item run is polled for status and `partial_text`. */
const RUN_POLL_MS = 2_500
/** Stop following a run after this long; surface a reason instead of silently hanging. */
const RUN_POLL_LIMIT_MS = 15 * 60 * 1000

/** Abortable delay used between run polls. */
function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = window.setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        window.clearTimeout(timer)
        resolve()
      },
      { once: true },
    )
  })
}

/** True once a run has left the active state: review on success, or a non-`none` hold. */
function runFinished(detail: WorkItemDetail): boolean {
  return detail.status === 'review' || detail.status === 'accepted' || detail.hold !== 'none'
}

interface WorkItemCardProps {
  projectId: string
  itemId: string
  items: WorkItem[]
  memberLabel: (kind: string | null, ref: string | null) => string
  onEdit: (item: WorkItemDetail) => void
  onChanged: (item: WorkItem) => void
  onClose: () => void
  onOpenItem?: (id: string) => void
  onAddFollowing?: (id: string) => void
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
  onOpenItem,
  onAddFollowing,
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
  const [polling, setPolling] = useState(false)
  const [partialText, setPartialText] = useState<string | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const pollRef = useRef<AbortController | null>(null)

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

  const stopPolling = useCallback((): void => {
    pollRef.current?.abort()
    pollRef.current = null
    setPolling(false)
  }, [])

  /**
   * Follow the active run: re-read the item until it leaves `in_progress` or gets
   * a hold, surfacing `partial_text` from the run resource. Capped in time so a
   * stuck run shows a reason instead of polling forever.
   */
  const startPolling = useCallback((): void => {
    if (pollRef.current) {
      return
    }
    const controller = new AbortController()
    pollRef.current = controller
    setPolling(true)
    setRunError(null)
    void (async () => {
      const startedAt = Date.now()
      while (!controller.signal.aborted) {
        let updated: WorkItemDetail
        try {
          updated = await projectWorkspaceApi.getWorkItem(projectId, itemId, controller.signal)
        } catch (caught) {
          if (isAbortError(caught) || controller.signal.aborted) {
            break
          }
          setRunError(toUserMessage(caught))
          break
        }
        setDetail(updated)
        if (updated.run_id) {
          try {
            const run = await agentRunsApi.getRun(updated.run_id, controller.signal)
            if (run.partial_text) {
              setPartialText(run.partial_text)
            }
            if (run.status === 'failed') {
              setRunError(
                (run.error && run.error.trim()) || t('project.workspace.plan.card.runError'),
              )
            }
          } catch (caught) {
            if (!isAbortError(caught) && !controller.signal.aborted) {
              // Transient read error: keep polling, the item state is authoritative.
            }
          }
        }
        if (runFinished(updated)) {
          onChanged(updated)
          break
        }
        if (Date.now() - startedAt > RUN_POLL_LIMIT_MS) {
          setRunError(t('project.workspace.plan.card.runTimeout'))
          break
        }
        await wait(RUN_POLL_MS, controller.signal)
      }
      if (pollRef.current === controller) {
        pollRef.current = null
        setPolling(false)
      }
    })()
  }, [itemId, onChanged, projectId, t])

  // Resume following a run that is already active (e.g. after reopening the card).
  useEffect(() => {
    if (detail && detail.status === 'in_progress' && detail.hold === 'none') {
      startPolling()
    }
  }, [detail, startPolling])

  useEffect(() => () => stopPolling(), [stopPolling])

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

  const allowed = detail ? TRANSITIONS[detail.status] ?? [] : []
  const canAccept = detail
    ? detail.status === 'review' || detail.status === 'in_progress' || detail.status === 'ready'
    : false

  const showRun = detail ? RUNNABLE_STATUSES.includes(detail.status as WorkItemStatus) : false
  const runnable = Boolean(detail && detail.hold === 'none' && detail.assignee_kind === 'agent')
  const active = polling || Boolean(detail && detail.status === 'in_progress' && detail.hold === 'none')
  const runDisabledReason = !detail
    ? null
    : detail.hold !== 'none'
      ? t('project.workspace.plan.card.runHold')
      : detail.assignee_kind !== 'agent'
        ? t('project.workspace.plan.card.runNoAgent')
        : null

  async function runTask(): Promise<void> {
    if (busy || !runnable) {
      return
    }
    setBusy(true)
    setActionError(null)
    setRunError(null)
    setPartialText(null)
    try {
      await projectWorkspaceApi.runWorkItem(projectId, itemId)
      startPolling()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function cancelRun(): Promise<void> {
    if (busy) {
      return
    }
    setBusy(true)
    setActionError(null)
    try {
      await projectWorkspaceApi.cancelWorkItem(projectId, itemId)
      stopPolling()
      await load()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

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
            <span className="text-xs text-content-muted">
              {t('project.workspace.redesign.priority')}: {t(`project.workspace.redesign.priority_${detail.priority ?? 'normal'}`)}
            </span>
          </div>
          {detail.conversation_id ? <Link to={`/c/${detail.conversation_id}`} className="inline-flex rounded-lg border border-line px-3 py-2 text-sm text-accent hover:border-accent">{t('project.workspace.redesign.openTaskDiscussion')}</Link> : null}

          {actionError || error ? (
            <p
              role="alert"
              className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              {actionError || error}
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
                  <li key={`${material.file_id}:${material.role}`} className="text-sm text-content">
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
                {detail.dependencies.map((id) => (
                  <li key={id} className="text-sm text-content">
                    <button type="button" disabled={!onOpenItem || !items.some((item) => item.id === id)}
                      onClick={() => onOpenItem?.(id)}
                      className="rounded px-1 py-1 text-left text-accent-soft underline decoration-accent/30 underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:text-content-muted">
                      {items.find((candidate) => candidate.id === id)?.title ?? t('project.workspace.redesign.missingDependency')}
                    </button>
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

          {active || runError ? (
            <div className="space-y-1.5 rounded-xl border border-line bg-elevated/[0.05] p-3">
              <p className="text-xs font-medium text-content-muted">
                {t('project.workspace.plan.card.runProgress')}
              </p>
              {active ? (
                <p
                  role="status"
                  aria-live="polite"
                  className="flex items-center gap-2 text-sm text-content"
                >
                  <Spinner size="sm" />
                  {t('project.workspace.plan.card.runWaiting')}
                  {' · '}
                  {t(`project.workspace.plan.status.${detail.status}`)}
                </p>
              ) : null}
              {partialText ? (
                <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-app/60 p-2 text-xs text-content-muted">
                  {partialText}
                </pre>
              ) : null}
              {runError ? (
                <p role="alert" className="text-sm text-red-200">
                  {runError}
                </p>
              ) : null}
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
            {onAddFollowing ? (
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => onAddFollowing(itemId)}>
                {t('project.workspace.redesign.addFollowing')}
              </Button>
            ) : null}
            {showRun ? (
              active ? (
                <Button
                  variant="secondary"
                  size="sm"
                  icon={<StopIcon className="h-4 w-4" />}
                  loading={busy}
                  onClick={() => void cancelRun()}
                >
                  {t('project.workspace.plan.card.stop')}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  size="sm"
                  icon={<PlayIcon className="h-4 w-4" />}
                  disabled={!runnable || busy}
                  aria-describedby={runDisabledReason ? 'work-item-run-hint' : undefined}
                  title={runDisabledReason ?? undefined}
                  onClick={() => void runTask()}
                >
                  {t('project.workspace.plan.card.run')}
                </Button>
              )
            ) : null}
            {runDisabledReason && showRun && !active ? (
              <span id="work-item-run-hint" className="text-xs text-content-muted">
                {runDisabledReason}
              </span>
            ) : null}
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
