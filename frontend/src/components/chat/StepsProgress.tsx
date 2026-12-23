import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { StreamToolEvent } from '../../api/types'
import { cn } from '../../lib/cn'
import { buildSteps } from '../../lib/toolSteps'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { ActivityIcon, AlertIcon, CheckIcon, ChevronDownIcon } from '../ui/Icons'

interface StepsProgressProps {
  tools: StreamToolEvent[]
  /** Whether the stream is still producing output (drives the running indicator). */
  running: boolean
  /** Stable id used to link the toggle button to the step list. */
  id?: string
}

export function StepsProgress({ tools, running, id = 'stream-progress' }: StepsProgressProps): JSX.Element | null {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  // Expanded by default: the user should always see which steps the agent is
  // taking (and that it is working) instead of a frozen spinner.
  const [open, setOpen] = useState(true)
  const steps = useMemo(() => buildSteps(tools), [tools])

  if (steps.length === 0) {
    return null
  }

  const nameOf = (skill: string): string =>
    skills.find((item) => item.key === skill)?.name ?? skill

  const hasRunning = steps.some((step) => step.status === 'running')
  const hasError = steps.some((step) => step.status === 'error')
  const statusLabel = hasRunning || (running && steps.length > 0)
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
        <ActivityIcon aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-accent-soft" />
        <span className="truncate font-medium text-content">{t('steps.title')}</span>
        <span className="shrink-0">{t('steps.count', { count: steps.length })}</span>
        <span aria-hidden="true" className="ml-auto flex shrink-0 items-center gap-1.5">
          <span
            className={cn(
              'inline-block h-1.5 w-1.5 rounded-full',
              hasRunning ? 'animate-pulse bg-accent-soft' : hasError ? 'bg-red-400' : 'bg-mint',
            )}
          />
          <span>{statusLabel}</span>
        </span>
      </button>

      <ul
        id={listId}
        role="list"
        hidden={!open}
        className="mt-1.5 space-y-1.5 rounded-lg border border-line bg-elevated/[0.04] px-2.5 py-2"
      >
        {steps.map((step, index) => {
          const name = nameOf(step.skill)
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
                  <span className="truncate font-medium text-content">{name}</span>
                  {step.skill === 'run_python' ? (
                    <span className="shrink-0 rounded-full border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-content-muted">
                      {t('tool.sandbox')}
                    </span>
                  ) : null}
                </span>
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