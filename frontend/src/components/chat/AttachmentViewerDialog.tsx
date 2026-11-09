import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AttachmentRead, ExtractedText } from '../../api/types'
import type { DocumentPreview } from '../../lib/documentPreview'
import { formatFileSize } from '../../lib/workspaceFiles'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

interface AttachmentViewerDialogProps {
  open: boolean
  attachment: AttachmentRead
  text: ExtractedText | null
  loading: boolean
  preview: DocumentPreview | null
  previewLoading: boolean
  error: string | null
  onClose: () => void
  onDownload: () => void
}

const DOC_STYLES =
  'max-h-[60vh] overflow-auto rounded-lg border border-line bg-white p-5 text-[13px] leading-6 text-slate-800 ' +
  '[&_h1]:mb-3 [&_h1]:text-xl [&_h1]:font-bold [&_h2]:mb-2 [&_h2]:mt-4 [&_h2]:text-lg [&_h2]:font-semibold ' +
  '[&_h3]:mb-2 [&_h3]:mt-3 [&_h3]:font-semibold [&_p]:my-2 [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-6 ' +
  '[&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-6 [&_li]:my-1 [&_table]:my-3 [&_table]:w-full ' +
  '[&_table]:border-collapse [&_th]:border [&_th]:border-slate-300 [&_th]:bg-slate-100 [&_th]:p-1.5 ' +
  '[&_th]:text-left [&_td]:border [&_td]:border-slate-300 [&_td]:p-1.5 [&_strong]:font-semibold ' +
  '[&_a]:text-cyan-700 [&_a]:underline'

export function AttachmentViewerDialog({
  open,
  attachment,
  text,
  loading,
  preview,
  previewLoading,
  error,
  onClose,
  onDownload,
}: AttachmentViewerDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [tab, setTab] = useState<'doc' | 'text'>('doc')
  const hasText = Boolean(text?.text)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={attachment.name}
      description={`${attachment.path} · ${formatFileSize(attachment.size_bytes)}`}
      size="lg"
      footer={
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[11px] text-content-muted" title={attachment.path}>
            {attachment.path}
          </span>
          <div className="flex shrink-0 items-center gap-2">
            <Button variant="ghost" size="sm" onClick={onDownload}>
              {t('attach.viewerDownload')}
            </Button>
            <Button variant="secondary" size="sm" onClick={onClose}>
              {t('common.close')}
            </Button>
          </div>
        </div>
      }
    >
      <div className="mb-3 inline-flex rounded-lg border border-line bg-app/40 p-0.5 text-xs">
        <button
          type="button"
          onClick={() => setTab('doc')}
          aria-pressed={tab === 'doc'}
          className={cn(
            'rounded-md px-3 py-1.5 transition-colors',
            tab === 'doc' ? 'bg-accent/15 text-content' : 'text-content-muted hover:text-content',
          )}
        >
          {t('attach.viewerTabDocument')}
        </button>
        <button
          type="button"
          onClick={() => setTab('text')}
          aria-pressed={tab === 'text'}
          className={cn(
            'rounded-md px-3 py-1.5 transition-colors',
            tab === 'text' ? 'bg-accent/15 text-content' : 'text-content-muted hover:text-content',
          )}
        >
          {t('attach.viewerTabText')}
        </button>
      </div>

      {tab === 'doc' ? (
        previewLoading ? (
          <p className="text-sm text-content-muted">{t('attach.viewerPreviewLoading')}</p>
        ) : preview === null || preview.kind === 'none' ? (
          <p className="text-sm text-content-muted">{t('attach.viewerPreviewUnavailable')}</p>
        ) : preview.kind === 'pdf' ? (
          <iframe
            title={attachment.name}
            src={preview.url}
            className="h-[60vh] w-full rounded-lg border border-line bg-white"
          />
        ) : preview.kind === 'image' ? (
          <div className="flex max-h-[60vh] justify-center overflow-auto rounded-lg border border-line bg-app/40 p-2">
            <img src={preview.url} alt={attachment.name} className="max-h-[58vh] max-w-full" />
          </div>
        ) : (
          <div
            className={DOC_STYLES}
            // Sanitized with DOMPurify in buildDocumentPreview.
            dangerouslySetInnerHTML={{ __html: preview.html }}
          />
        )
      ) : loading ? (
        <p className="text-sm text-content-muted">{t('attach.viewerLoading')}</p>
      ) : error ? (
        <p role="alert" className="text-sm text-red-300">
          {error}
        </p>
      ) : hasText && text ? (
        <div className="space-y-2">
          <p className="rounded-lg border border-line bg-elevated/[0.06] px-3 py-2 text-[11px] leading-4 text-content-muted">
            {t('attach.viewerAnonymizedNote')}
          </p>
          {text.redactions > 0 ? (
            <p className="text-[11px] text-amber-200/90">
              {t('attach.viewerRedactions', { count: text.redactions })}
            </p>
          ) : null}
          <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-app/60 p-3 text-[12px] leading-5 text-content">
            {text.text}
          </pre>
        </div>
      ) : (
        <p className="text-sm text-content-muted">{t('attach.viewerUnavailable')}</p>
      )}
    </Modal>
  )
}