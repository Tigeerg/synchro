import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { PlanStep } from '../../api/types'
import { cn } from '../../lib/cn'
import { CheckIcon, ChevronDownIcon } from '../ui/Icons'

/**
 * Focus Chain panel: the agent's persistent plan for this chat. It survives
 * context compaction because it is stored on the conversation, and it is shown
 * above the messages so the user can see what remains.
 */
export function PlanPanel({ steps }: { steps: PlanStep[] }): JSX.Element | null {
  const { t } = useTranslation()
  const [open, setOpen] = useState(true)

  if (!steps || steps.length === 0) {
    return null
  }
  const done = steps.filter((step) => step.status === 'done').length
  const active = steps.some((step) => step.status === 'in_progress')

  return (
    <div className="mx-auto w-full max-w-3xl px-3 pt-3 sm:px-6">
      <div
        className={cn(
          'rounded-xl border bg-surface/50',
          active ? 'border-accent/30' : 'border-line',
        )}
      >
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="flex w-full items-center gap-2 px-3 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronDownIcon
            className={cn(
              'h-3.5 w-3.5 shrink-0 text-content-muted transition-transform',
              open && 'rotate-180',
            )}
          />
          <span className="min-w-0 flex-1 truncate text-xs font-semibold uppercase tracking-wide text-content-muted">
            {t('chat.planTitle')}
          </span>
          <span className="shrink-0 text-[11px] tabular-nums text-content-muted">
            {t('chat.planProgress', { done, total: steps.length })}
          </span>
        </button>
        {open ? (
          <ol className="space-y-1 px-3 pb-2.5 pt-0.5">
            {steps.map((step, index) => (
              <li key={`${index}-${step.text}`} className="flex items-start gap-2 text-xs">
                {step.status === 'done' ? (
                  <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-mint/20 text-mint">
                    <CheckIcon className="h-3 w-3" />
                  </span>
                ) : step.status === 'in_progress' ? (
                  <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
                    <span className="h-2 w-2 animate-pulse rounded-full bg-accent-soft" />
                  </span>
                ) : (
                  <span
                    className="mt-0.5 h-4 w-4 shrink-0 rounded-full border border-line"
                    aria-hidden="true"
                  />
                )}
                <span
                  className={cn(
                    'min-w-0 break-words leading-5',
                    step.status === 'done'
                      ? 'text-content-muted line-through'
                      : step.status === 'in_progress'
                        ? 'font-medium text-content'
                        : 'text-content-muted',
                  )}
                >
                  {step.text}
                </span>
              </li>
            ))}
          </ol>
        ) : null}
      </div>
    </div>
  )
}
