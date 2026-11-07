import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractedText, WorkspaceFile } from '../../api/types'
import { extractPolicyKey, truncateText, EXTRACT_PREVIEW_MAX } from '../../lib/extract'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

interface ExtractTextViewerProps {
  open: boolean
  file: WorkspaceFile | null
  loading: boolean
  result: ExtractedText | null
  error: string | null
  onClose: () => void
}

function DisplayedText({ text }: { text: string }): JSX.Element {
  const { t } = useTranslation()
  const long = text.length > EXTRACT_PREVIEW_MAX
  const [expanded, setExpanded] = useState(!long)

  useEffect(() => {
    setExpanded(!long)
  }, [text, long])

  return (
    <div className="space-y-3">
      <pre className="max-h-[55dvh] overflow-y-auto whitespace-pre-wrap break-words rounded-xl border border-line bg-app/60 px-3 py-2 font-mono text-[13px] leading-relaxed text-content-muted">
        {expanded ? text : truncateText(text)}
      </pre>
      {long ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setExpanded((value) => !value)}
          aria-expanded={expanded}
        >
          {expanded ? t('extract.collapse') : t('extract.expand')}
        </Button>
      ) : null}
    </div>
  )
}

export function ExtractTextViewer({
  open,
  file,
  loading,
  result,
  error,
  onClose,
}: ExtractTextViewerProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="lg"
      title={t('extract.viewTitle', { name: file?.name ?? '' })}
      description={t('extract.viewDescription')}
      footer={
        <Button variant="secondary" onClick={onClose}>
          {t('common.close')}
        </Button>
      }
    >
      <div className="space-y-4">
        {loading ? (
          <div className="flex justify-center py-8">
            <Spinner size="sm" label={t('extract.loading')} />
          </div>
        ) : error ? (
          <p
            role="alert"
            className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            {error}
          </p>
        ) : !result || !result.text ? (
          <p className="text-sm text-content-muted">{t('extract.noText')}</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs text-content-muted">
              <span className="font-medium text-emerald-300">
                {t('extract.redactions', { count: result.redactions })}
              </span>
              <span aria-hidden="true">·</span>
              <span>{t('extract.policyLabel', { policy: t(extractPolicyKey(result.policy)) })}</span>
            </div>
            <DisplayedText text={result.text} />
          </>
        )}
      </div>
    </Modal>
  )
}