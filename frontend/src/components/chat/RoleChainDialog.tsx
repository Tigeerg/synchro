import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { streamRoleChain, streamSubagent } from '../../api/chainStream'
import { toUserMessage } from '../../api/errors'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

interface RoleChainDialogProps {
  open: boolean
  conversationId: string
  onClose: () => void
  /** Called after the chain persists its result so the chat reloads messages. */
  onFinished?: () => void
}

interface Step {
  role: string
  index: number
  total: number
  status: 'running' | 'done' | 'error'
  text: string
}

/**
 * Run a task through a chain of roles (Куратор → Исполнитель → Ревьюер). Each role
 * works in an isolated context server-side; here we only show progress and the
 * final result.
 */
export function RoleChainDialog({
  open,
  conversationId,
  onClose,
  onFinished,
}: RoleChainDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [task, setTask] = useState('')
  const [rolesInput, setRolesInput] = useState('')
  const [running, setRunning] = useState(false)
  const [asBranch, setAsBranch] = useState(false)
  const [steps, setSteps] = useState<Step[]>([])
  const [finalText, setFinalText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const controllerRef = useRef<AbortController | null>(null)

  function reset(): void {
    controllerRef.current?.abort()
    controllerRef.current = null
    setTask('')
    setRolesInput('')
    setRunning(false)
    setSteps([])
    setFinalText('')
    setError(null)
  }

  function close(): void {
    reset()
    onClose()
  }

  async function start(): Promise<void> {
    const trimmed = task.trim()
    if (!trimmed) {
      return
    }
    const roles = rolesInput
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
    const controller = new AbortController()
    controllerRef.current = controller
    setRunning(true)
    setSteps([])
    setFinalText('')
    setError(null)
    const handleEvent = (event: {
      kind: string
      role: string
      index: number
      total: number
      text: string
      error: string
      messageId: string
    }): void => {
      if (event.kind === 'role_start') {
        setSteps((current) => [
          ...current,
          { role: event.role, index: event.index, total: event.total, status: 'running', text: '' },
        ])
      } else if (event.kind === 'delta') {
        setSteps((current) =>
          current.map((step) =>
            step.role === event.role && step.index === event.index
              ? { ...step, status: 'running', text: event.text }
              : step,
          ),
        )
      } else if (event.kind === 'role_done') {
        setSteps((current) =>
          current.map((step) =>
            step.role === event.role && step.index === event.index
              ? { ...step, status: 'done', text: event.text }
              : step,
          ),
        )
      } else if (event.kind === 'error') {
        setError(event.error || t('chat.chainError'))
      } else if (event.kind === 'done') {
        setFinalText(event.text)
        if (event.messageId) {
          onFinished?.()
        }
      }
    }
    try {
      if (asBranch) {
        const role = roles[0] || 'curator'
        await streamSubagent(conversationId, trimmed, role, handleEvent, controller.signal)
      } else {
        await streamRoleChain(
          conversationId,
          trimmed,
          roles.length > 0 ? roles : undefined,
          handleEvent,
          controller.signal,
        )
      }
    } catch (caught) {
      if (!controller.signal.aborted) {
        setError(toUserMessage(caught))
      }
    } finally {
      setRunning(false)
      controllerRef.current = null
    }
  }

  function stop(): void {
    controllerRef.current?.abort()
    controllerRef.current = null
    setRunning(false)
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title={t('chat.chainTitle')}
      description={t('chat.chainIntro')}
      size="lg"
      footer={
        running ? (
          <Button variant="ghost" size="sm" onClick={stop}>
            {t('chat.chainStop')}
          </Button>
        ) : (
          <Button variant="primary" size="sm" onClick={() => void start()} disabled={!task.trim()}>
            {t('chat.chainStart')}
          </Button>
        )
      }
    >
      <div className="space-y-3">
        <textarea
          value={task}
          onChange={(event) => setTask(event.target.value)}
          placeholder={t('chat.chainTaskPlaceholder')}
          rows={3}
          disabled={running}
          className="w-full resize-none rounded-lg border border-line bg-surface/80 px-3 py-2 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
        />
        <input
          value={rolesInput}
          onChange={(event) => setRolesInput(event.target.value)}
          placeholder={t('chat.chainRolesPlaceholder')}
          disabled={running}
          className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-xs text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
        />
        <label className="flex items-center gap-2 text-xs text-content-muted">
          <input
            type="checkbox"
            checked={asBranch}
            onChange={(event) => setAsBranch(event.target.checked)}
            disabled={running}
            className="h-4 w-4 accent-accent"
          />
          {t('chat.chainAsBranch')}
        </label>
        {error ? (
          <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-200">
            {error}
          </p>
        ) : null}
        {steps.length > 0 ? (
          <ol className="space-y-2">
            {steps.map((step) => (
              <li
                key={`${step.index}-${step.role}`}
                className="rounded-xl border border-line bg-surface/50 px-3 py-2"
              >
                <div className="flex items-center gap-2 text-xs font-medium text-content">
                  <span className="min-w-0 flex-1 truncate">
                    {step.index}/{step.total} · {step.role}
                  </span>
                  <span className="text-content-muted">
                    {step.status === 'running'
                      ? t('chat.chainRoleRunning')
                      : step.status === 'done'
                        ? t('chat.chainRoleDone')
                        : t('chat.chainError')}
                  </span>
                </div>
                {step.text ? (
                  <p className="mt-1 whitespace-pre-wrap break-words text-xs text-content-muted">
                    {step.text}
                  </p>
                ) : null}
              </li>
            ))}
          </ol>
        ) : null}
        {finalText ? (
          <div className="rounded-xl border border-accent/30 bg-accent/[0.06] px-3 py-2">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-accent-soft">
              {t('chat.chainResult')}
            </p>
            <p className="mt-1 whitespace-pre-wrap break-words text-sm text-content">{finalText}</p>
          </div>
        ) : null}
      </div>
    </Modal>
  )
}
