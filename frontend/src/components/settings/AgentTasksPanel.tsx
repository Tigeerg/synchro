import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { agentApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { AgentTask, AgentTaskStatus, DeviceKey } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, ChevronDownIcon, RefreshIcon, StopIcon } from '../ui/Icons'
import { Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'
import { formatDateTime } from '../../lib/format'
import { cn } from '../../lib/cn'
import { isDocumentHidden } from '../../lib/visibility'

interface AgentTasksPanelProps {
  device: DeviceKey
}

const ACTIVE_STATUSES: AgentTaskStatus[] = ['queued', 'sent', 'running']

function hasActiveTask(tasks: AgentTask[]): boolean {
  return tasks.some((task) => ACTIVE_STATUSES.includes(task.status))
}

/** Split a command string into argv: simple whitespace split, ignoring empty tokens. */
export function parseCommandToArgv(command: string): string[] {
  return command.trim().split(/\s+/).filter(Boolean)
}

interface StatusTone {
  badge: string
  pulse?: boolean
}

const STATUS_TONES: Record<AgentTaskStatus, StatusTone> = {
  queued: { badge: 'bg-accent/10 text-accent-soft', pulse: true },
  sent: { badge: 'bg-accent/10 text-accent-soft', pulse: true },
  running: { badge: 'bg-accent/10 text-accent-soft', pulse: true },
  ok: { badge: 'bg-mint/10 text-mint-soft' },
  failed: { badge: 'bg-red-500/10 text-red-300' },
  cancelled: { badge: 'bg-elevated/[0.2] text-content-muted' },
}

export function AgentTasksPanel({ device }: AgentTasksPanelProps): JSX.Element {
  const { t } = useTranslation()
  const [tasks, setTasks] = useState<AgentTask[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [command, setCommand] = useState('')
  const [cwd, setCwd] = useState('')
  const [timeoutStr, setTimeoutStr] = useState(t('agentTasks.timeoutDefault'))
  const [submitting, setSubmitting] = useState(false)
  const [cancelTarget, setCancelTarget] = useState<AgentTask | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const requestCounter = useRef(0)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const counter = ++requestCounter.current
      const data = await agentApi.listTasks(device.id, 50, signal)
      // Ignore stale responses if a newer load started meanwhile.
      if (counter !== requestCounter.current) {
        return
      }
      setTasks(data.items)
    } catch (caught) {
      if (isAbortError(caught)) {
        return
      }
      setError(toUserMessage(caught))
    } finally {
      if (signal?.aborted !== true) {
        setLoading(false)
      }
    }
  }, [device.id])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  // Auto-refresh every 5 s while any task is still active.
  const isActive = hasActiveTask(tasks)
  useEffect(() => {
    if (!isActive) {
      return
    }
    const id = window.setInterval(() => {
      if (isDocumentHidden()) {
        // Background tab/PWA: skip network polling while hidden (BUG-007).
        return
      }
      void load()
    }, 5000)
    // On return to a visible tab, catch up on a task that settled meanwhile.
    const onVisible = (): void => {
      if (!isDocumentHidden() && hasActiveTask(tasks)) {
        void load()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [isActive, load, tasks])

  function parseTimeout(): number | null {
    const value = Number(timeoutStr)
    if (!Number.isFinite(value)) {
      return null
    }
    return Math.round(value)
  }

  async function handleRun(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const argv = parseCommandToArgv(command)
    if (argv.length === 0 || submitting) {
      return
    }
    const timeout = parseTimeout()
    if (timeout === null || timeout < 1 || timeout > 600) {
      setError(t('agentTasks.timeoutError'))
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await agentApi.createTask({
        device_id: device.id,
        argv,
        cwd: cwd.trim() ? cwd.trim() : null,
        timeout_seconds: timeout,
      })
      setCommand('')
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  async function handleCancel(): Promise<void> {
    if (!cancelTarget || cancelling) {
      return
    }
    setCancelling(true)
    setError(null)
    try {
      await agentApi.cancelTask(cancelTarget.id)
      setCancelTarget(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setCancelling(false)
    }
  }

  return (
    <div className="mt-5 rounded-xl border border-line bg-app/30 p-4" aria-busy={loading}>
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-content">{t('agentTasks.title')}</h3>
        <Button
          variant="ghost"
          size="sm"
          icon={<RefreshIcon />}
          onClick={() => void load()}
          disabled={loading}
        >
          {t('agentTasks.refresh')}
        </Button>
      </div>

      {error ? (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <form onSubmit={(event) => void handleRun(event)} className="mt-4 space-y-3">
        <Input
          value={command}
          onChange={(event) => setCommand(event.target.value)}
          label={t('agentTasks.command')}
          placeholder={t('agentTasks.commandPlaceholder')}
          containerClassName="w-full"
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            value={cwd}
            onChange={(event) => setCwd(event.target.value)}
            label={t('agentTasks.cwd')}
            placeholder={t('agentTasks.cwdPlaceholder')}
            containerClassName="w-full"
          />
          <Input
            value={timeoutStr}
            onChange={(event) => setTimeoutStr(event.target.value)}
            label={t('agentTasks.timeout')}
            inputMode="numeric"
            type="number"
            min={1}
            max={600}
            containerClassName="w-full"
          />
        </div>
        <p className="text-xs leading-5 text-content-muted">{t('agentTasks.runHint')}</p>
        <Button type="submit" variant="secondary" loading={submitting} disabled={!command.trim()}>
          {t('agentTasks.run')}
        </Button>
      </form>

      <div className="mt-5">
        {loading ? (
          <div className="flex items-center gap-2 py-3 text-sm text-content-muted">
            <Spinner size="sm" /> {t('agentTasks.loading')}
          </div>
        ) : tasks.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line px-3 py-4 text-sm text-content-muted">
            {t('agentTasks.empty')}
          </div>
        ) : (
          <ul className="divide-y divide-line rounded-xl border border-line">
            {tasks.map((task) => {
              const expanded = task.id === expandedId
              const active = ACTIVE_STATUSES.includes(task.status)
              const tone = STATUS_TONES[task.status]
              return (
                <li key={task.id} className="px-3 py-3">
                  <button
                    type="button"
                    onClick={() => setExpandedId(expanded ? null : task.id)}
                    aria-expanded={expanded}
                    aria-label={t('agentTasks.expandAria', { argv: task.argv.join(' ') })}
                    className="flex w-full items-center gap-3 rounded-lg px-1 py-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <ChevronDownIcon
                      className={cn(
                        'h-4 w-4 shrink-0 text-content-muted transition-transform',
                        expanded && 'rotate-180',
                      )}
                    />
                    <span
                      className={cn(
                        'shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium',
                        tone.badge,
                        tone.pulse && 'animate-pulse',
                      )}
                    >
                      {t(`agentTasks.status.${task.status}`)}
                    </span>
                    <span className="min-w-0 flex-1 truncate font-mono text-xs text-content">
                      {task.argv.join(' ')}
                    </span>
                    <span className="hidden shrink-0 text-[11px] text-content-muted sm:inline">
                      {formatDateTime(task.created_at)}
                    </span>
                  </button>

                  {active ? (
                    <div className="mt-2 flex justify-end">
                      <Button
                        variant="ghost"
                        size="sm"
                        icon={<StopIcon />}
                        onClick={() => setCancelTarget(task)}
                      >
                        {t('agentTasks.cancel')}
                      </Button>
                    </div>
                  ) : null}

                  {expanded ? (
                    <dl className="mt-2 space-y-2 rounded-xl border border-line bg-elevated/[0.04] px-3 py-3 text-xs">
                      <div className="flex flex-wrap gap-x-6 gap-y-1">
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.argv')}</dt>
                          <dd className="font-mono text-content">{task.argv.join(' ')}</dd>
                        </div>
                        {task.cwd ? (
                          <div>
                            <dt className="text-content-muted">{t('agentTasks.cwdValue')}</dt>
                            <dd className="font-mono text-content">{task.cwd}</dd>
                          </div>
                        ) : null}
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.timeout')}</dt>
                          <dd className="text-content">{task.timeout_seconds}</dd>
                        </div>
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.createdLabel')}</dt>
                          <dd className="text-content">{formatDateTime(task.created_at)}</dd>
                        </div>
                      </div>
                      {task.status === 'ok' || task.status === 'failed' ? (
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.exitCode')}</dt>
                          <dd className="font-mono text-content">
                            {task.exit_code ?? '—'}
                          </dd>
                        </div>
                      ) : null}
                      {task.error ? (
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.error')}</dt>
                          <dd className="whitespace-pre-wrap break-words font-mono text-red-300">
                            {task.error}
                          </dd>
                        </div>
                      ) : null}
                      {task.output ? (
                        <div>
                          <dt className="text-content-muted">{t('agentTasks.output')}</dt>
                          <dd className="max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-content">
                            {task.output}
                          </dd>
                        </div>
                      ) : null}
                      {!task.output && !task.error ? (
                        <p className="text-content-muted">{t('agentTasks.noDetails')}</p>
                      ) : null}
                    </dl>
                  ) : null}
                </li>
              )
            })}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={cancelTarget !== null}
        title={t('agentTasks.cancelTitle')}
        description={t('agentTasks.cancelConfirm', {
          argv: cancelTarget?.argv.join(' ') ?? '',
        })}
        confirmLabel={t('agentTasks.cancel')}
        loading={cancelling}
        onConfirm={() => void handleCancel()}
        onClose={() => setCancelTarget(null)}
      />
    </div>
  )
}
