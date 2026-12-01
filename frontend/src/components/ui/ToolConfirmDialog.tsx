import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './Button'

interface ToolConfirmDialogProps {
  open: boolean
  /** Tool/skill key the assistant wants to run (e.g. "create_project"). */
  skill: string
  /** Short human-readable action summary from the backend. */
  summary?: string
  /** Raw tool arguments, shown as pretty JSON exactly as they will run. */
  arguments?: Record<string, unknown> | null
  danger?: boolean
  loading?: boolean
  onApprove: () => void
  onReject: () => void
}

/**
 * Inline tool-approval prompt modelled on OpenCode/Cline: it is embedded in the
 * chat right above the composer (NOT a full-screen modal over the page). It shows
 * the tool that is about to run, its arguments as formatted JSON (collapsible),
 * and explicit Approve/Reject buttons. Used by both the main chat and the
 * embedded assistant chat so confirmation looks identical everywhere.
 */
export function ToolConfirmDialog({
  open,
  skill,
  summary,
  arguments: toolArguments,
  danger = false,
  loading = false,
  onApprove,
  onReject,
}: ToolConfirmDialogProps): JSX.Element | null {
  const { t } = useTranslation()

  const argsText = useMemo(() => {
    if (!toolArguments || Object.keys(toolArguments).length === 0) {
      return ''
    }
    // Drop the scaffolding `confirm` flag — it is added by the resolver, not the
    // action the user is approving.
    const { confirm: _confirm, ...rest } = toolArguments
    if (Object.keys(rest).length === 0) {
      return ''
    }
    try {
      return JSON.stringify(rest, null, 2)
    } catch {
      return ''
    }
  }, [toolArguments])

  if (!open) {
    return null
  }

  return (
    <div
      role="alertdialog"
      aria-label={t('chat.toolConfirmTitle')}
      className="mx-auto w-full max-w-3xl px-3 pb-1 sm:px-6"
    >
      <div className="overflow-hidden rounded-xl border border-accent/40 bg-surface shadow-panel">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
          <span className="text-xs font-medium text-content">{t('chat.toolConfirmTitle')}</span>
          <code className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-xs text-content-muted">
            {skill}
          </code>
        </div>
        <div className="space-y-2 px-3 py-2">
          {summary ? <p className="text-sm leading-6 text-content">{summary}</p> : null}
          {argsText ? (
            <details className="group">
              <summary className="cursor-pointer select-none text-[11px] uppercase tracking-wide text-content-muted">
                {t('chat.toolConfirmArgs')}
              </summary>
              <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-surface-muted/60 px-3 py-2 font-mono text-xs leading-5 text-content">
                {argsText}
              </pre>
            </details>
          ) : null}
        </div>
        <div className="flex justify-end gap-2 border-t border-line px-3 py-2">
          <Button variant="ghost" size="sm" onClick={onReject} disabled={loading}>
            {t('chat.toolConfirmReject')}
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} size="sm" onClick={onApprove} loading={loading}>
            {t('chat.toolConfirmApprove')}
          </Button>
        </div>
      </div>
    </div>
  )
}
