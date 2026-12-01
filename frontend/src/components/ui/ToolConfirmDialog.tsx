import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './Button'
import { Modal } from './Modal'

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
 * Tool-approval dialog modelled on OpenCode/Cline: show the tool that is about to
 * run, its arguments as formatted JSON, and explicit Approve/Reject actions
 * (never a generic "delete" confirm). Used by both the main chat and the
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
}: ToolConfirmDialogProps): JSX.Element {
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

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!loading) {
          onReject()
        }
      }}
      title={t('chat.toolConfirmTitle')}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onReject} disabled={loading}>
            {t('chat.toolConfirmReject')}
          </Button>
          <Button
            variant={danger ? 'danger' : 'primary'}
            onClick={onApprove}
            loading={loading}
          >
            {t('chat.toolConfirmApprove')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm leading-6 text-content-muted">{t('chat.toolConfirmIntro')}</p>
        <div className="rounded-lg border border-line bg-surface-muted/60">
          <div className="flex items-center gap-2 border-b border-line px-3 py-2">
            <span className="text-[11px] uppercase tracking-wide text-content-muted">
              {t('chat.toolConfirmTool')}
            </span>
            <code className="rounded bg-surface px-1.5 py-0.5 font-mono text-xs text-content">
              {skill}
            </code>
          </div>
          {summary ? <p className="px-3 py-2 text-sm text-content">{summary}</p> : null}
          {argsText ? (
            <div className="border-t border-line px-3 py-2">
              <div className="mb-1 text-[11px] uppercase tracking-wide text-content-muted">
                {t('chat.toolConfirmArgs')}
              </div>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-surface px-3 py-2 font-mono text-xs leading-5 text-content">
                {argsText}
              </pre>
            </div>
          ) : null}
        </div>
      </div>
    </Modal>
  )
}
