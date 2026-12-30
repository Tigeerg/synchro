import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { StreamToolEvent } from '../../api/types'
import { cn } from '../../lib/cn'
import { buildSteps, toolVerbKey, type ToolStep } from '../../lib/toolSteps'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { ActivityIcon, AlertIcon, CheckIcon, ChevronDownIcon } from '../ui/Icons'

interface StepsProgressProps {
  tools: StreamToolEvent[]
  /** Whether the stream is still producing output (drives the running indicator). */
  running: boolean
  /** Model reasoning for this block (shown inside the expanded panel). */
  reasoning?: string
  /** Stable id used to link the toggle button to the step list. */
  id?: string
}

export function StepsProgress({
  tools,
  running,
  reasoning = '',
  id = 'stream-progress',
}: StepsProgressProps): JSX.Element | null {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  // Compact like Gemini/OpenCode: one short status line, details on demand.
  const [open, setOpen] = useState(false)
  const steps = useMemo(() => buildSteps(tools), [tools])
  const reasoningText = reasoning.trim()

  if (steps.length === 0 && !reasoningText) {
    return null
  }

  const nameOf = (skill: string): string =>
    skills.find((item) => item.key === skill)?.name ?? skill

  const verbOf = (step: ToolStep): string => {
    const key = toolVerbKey(step.skill)
    return key ? t(key) : nameOf(step.skill)
  }
  const actionLine = (step: ToolStep): string => {
    const verb = verbOf(step)
    return step.action ? `${verb}: ${step.action}` : verb
  }

  const runningStep = steps.find((step) => step.status === 'running')
  const hasRunning = Boolean(runningStep)
  const hasError = steps.some((step) => step.status === 'error')
  const active = hasRunning || (Boolean(reasoningText) && running && steps.length === 0)

  const headline = hasRunning
    ? actionLine(runningStep as ToolStep)
    : active
      ? t('chat.activityThinking')
      : steps.length > 0
        ? t('steps.title')
        : t('chat.reasoning')

  const statusLabel = hasRunning || running
    ? t('steps.running')
    : hasError
      ? t('steps.error')
      : t('steps.done')

  const controlId = `${id}-control`
  const listId = `${id}-list`

  return (
    <div className="mb-2">
      <button
        type="button"
        id={controlId}
        aria-expanded={open}
        aria-controls={listId}
        title={open ? t('steps.collapse') : t('steps.expand')}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2 rounded-lg border border-line bg-elevated/[0.05] px-2.5 py-1.5 text-xs text-content-muted transition-colors hover:bg-elevated/[0.09] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <ChevronDownIcon
          aria-hidden="true"
          className={cn('h-3.5 w-3.5 shrink-0 transition-transform', open && 'rotate-180')}
        />
        <ActivityIcon
          aria-hidden="true"
          className={cn(
            'h-3.5 w-3.5 shrink-0 text-accent-soft',
            active && 'animate-pulse',
          )}
        />
        <span className="min-w-0 flex-1 truncate text-left font-medium text-content">
          {headline}
        </span>
        {steps.length > 0 ? (
          <>
            <span className="shrink-0">{t('steps.count', { count: steps.length })}</span>
            <span aria-hidden="true" className="flex shrink-0 items-center gap-1.5">
              <span
                className={cn(
                  'inline-block h-1.5 w-1.5 rounded-full',
                  hasRunning
                    ? 'animate-pulse bg-accent-soft'
                    : hasError
                      ? 'bg-red-400'
                      : 'bg-mint',
                )}
              />
              <span>{statusLabel}</span>
            </span>
          </>
        ) : (
          <span
            aria-hidden="true"
            className={cn(
              'inline-block h-1.5 w-1.5 shrink-0 rounded-full',
              active ? 'animate-pulse bg-accent-soft' : 'bg-mint',
            )}
          />
        )}
      </button>

      <ul
        id={listId}
        role="list"
        hidden={!open}
        className="mt-1.5 space-y-1.5 rounded-lg border border-line bg-elevated/[0.04] px-2.5 py-2"
      >
        {reasoningText ? (
          <li className="min-w-0 text-xs">
            <div className="mb-1 font-medium text-content-muted">{t('chat.reasoning')}</div>
            <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-black/[0.2] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-content-muted">
              {reasoningText}
            </pre>
          </li>
        ) : null}
        {steps.map((step, index) => {
          const verb = verbOf(step)
          return (
            <li
              key={step.callId ?? `${step.skill}-${index}`}
              className="flex min-w-0 items-start gap-2 text-xs"
            >
              <span
                aria-hidden="true"
                className={cn(
                  'mt-1 inline-block h-1.5 w-1.5 shrink-0 rounded-full',
                  step.status === 'running' && 'animate-pulse bg-accent-soft',
                  step.status === 'ok' && 'bg-mint',
                  step.status === 'error' && 'bg-red-400',
                )}
              />
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5">
                  <span className="truncate font-medium text-content">{verb}</span>
                  {step.skill === 'run_python' ? (
                    <span className="shrink-0 rounded-full border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-content-muted">
                      {t('tool.sandbox')}
                    </span>
                  ) : null}
                </span>
                {step.action ? (
                  <span className="block break-words text-content-muted">{step.action}</span>
                ) : null}
                {step.status === 'running' ? (
                  <span className="block text-content-muted">{t('steps.running')}</span>
                ) : (
                  <span className="block">
                    <span
                      aria-hidden="true"
                      className={cn(
                        'inline-flex items-center gap-1',
                        step.status === 'ok' && 'text-mint',
                        step.status === 'error' && 'text-red-400',
                      )}
                    >
                      {step.status === 'ok' ? (
                        <CheckIcon className="h-3 w-3" />
                      ) : (
                        <AlertIcon className="h-3 w-3" />
                      )}
                      <span className={cn(step.status === 'ok' ? 'text-content-muted' : 'text-red-200')}>
                        {step.status === 'ok' ? t('steps.done') : t('steps.error')}
                      </span>
                    </span>
                    {step.summary ? (
                      <span className="ml-1.5 text-content-muted">— {step.summary}</span>
                    ) : null}
                  </span>
                )}
                {step.detail ? (
                  <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-black/[0.25] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-content-muted">
                    {step.detail}
                  </pre>
                ) : null}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
