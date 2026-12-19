import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { PendingToolStatus } from '../../api/types'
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
  /** Durable action state; defaults to pending for older callers/tests. */
  status?: PendingToolStatus
  /** Stored outcome (success summary or error text). */
  result?: string | null
  /** Tool stdout/detail when available. */
  detail?: string | null
  /** Local confirmation error (network/409); not the tool result. */
  error?: string | null
  onApprove: () => void
  /** Optional remember-scope for the extra approve-and-remember button. */
  rememberScope?: 'project' | 'conversation' | null
  /** Approve the action and remember an allow rule for the scope. */
  onApproveRemember?: () => void
  remembering?: boolean
  onReject: () => void
  /** Close a terminal/unknown card (the next action appears after this). */
  onDismiss?: () => void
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
  status = 'pending',
  result = null,
  detail = null,
  error = null,
  onApprove,
  rememberScope = null,
  onApproveRemember,
  remembering = false,
  onReject,
  onDismiss,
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

  const executing = status === 'executing'
  const unknown = status === 'unknown'
  const decided = status === 'approved' || status === 'failed' || status === 'rejected'
  const title = unknown
    ? t('chat.toolConfirmUnknown')
    : executing
      ? t('chat.toolConfirmExecuting')
      : t('chat.toolConfirmTitle')

  return (
    <div
      role="alertdialog"
      aria-label={title}
      className="mx-auto w-full max-w-3xl px-3 pb-1 sm:px-6"
    >
      <div className="overflow-hidden rounded-xl border border-accent/40 bg-surface shadow-panel">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
          <span className="text-xs font-medium text-content">{title}</span>
          <code className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-xs text-content-muted">
            {skill}
          </code>
          {decided ? (
            <span
              className={`ml-auto text-[11px] ${
                status === 'failed' ? 'text-danger' : 'text-content-muted'
              }`}
            >
              {status === 'approved'
                ? t('chat.toolConfirmApproved')
                : status === 'rejected'
                  ? t('chat.toolConfirmRejected')
                  : t('chat.toolConfirmFailed')}
            </span>
          ) : null}
        </div>
        <div className="space-y-2 px-3 py-2">
          {summary ? <p className="text-sm leading-6 text-content">{summary}</p> : null}
          {unknown ? (
            <p className="text-xs leading-5 text-amber-700 dark:text-amber-300">
              {t('chat.toolConfirmUnknownHint')}
            </p>
          ) : null}
          {error ? (
            <p role="alert" className="text-xs leading-5 text-danger">
              {t('chat.toolConfirmError')}: {error}
            </p>
          ) : null}
          {result ? (
            <div>
              <p className="text-[11px] uppercase tracking-wide text-content-muted">
                {t('chat.toolConfirmResult')}
              </p>
              <p
                className={`mt-1 whitespace-pre-wrap break-words text-sm leading-6 ${
                  status === 'failed' ? 'text-danger' : 'text-content'
                }`}
              >
                {result}
              </p>
            </div>
          ) : null}
          {detail ? (
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-surface-muted/60 px-3 py-2 font-mono text-xs leading-5 text-content">
              {detail}
            </pre>
          ) : null}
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
          {executing ? (
            <span className="animate-pulse text-xs text-content-muted">
              {t('chat.toolConfirmExecuting')}
            </span>
          ) : status === 'pending' ? (
            <>
              {rememberScope ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => onApproveRemember?.()}
                  disabled={loading || remembering}
                >
                  {rememberScope === 'project'
                    ? t('chat.toolConfirmAllowProject')
                    : t('chat.toolConfirmAllowChat')}
                </Button>
              ) : null}
              <Button variant="ghost" size="sm" onClick={onReject} disabled={loading}>
                {t('chat.toolConfirmReject')}
              </Button>
              <Button
                variant={danger ? 'danger' : 'primary'}
                size="sm"
                onClick={onApprove}
                loading={loading}
              >
                {t('chat.toolConfirmApprove')}
              </Button>
            </>
          ) : (
            <Button variant="ghost" size="sm" onClick={onDismiss}>
              {t('chat.toolConfirmClose')}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
