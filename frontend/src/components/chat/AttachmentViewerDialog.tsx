import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createPortal } from 'react-dom'
import { renderAsync } from 'docx-preview'
import type { ExtractedText } from '../../api/types'
import type { DocumentPreview } from '../../lib/documentPreview'
import { formatFileSize } from '../../lib/workspaceFiles'
import { cn } from '../../lib/cn'
import { ArrowDownIcon, CloseIcon, EyeIcon } from '../ui/Icons'
import { FileTypeIcon } from '../ui/FileTypeIcon'

/** Minimal file identity the preview dialog needs (attachment or workspace file). */
export interface ViewerFileInfo {
  name: string
  mime?: string
  size_bytes: number
}

interface AttachmentViewerDialogProps {
  open: boolean
  file: ViewerFileInfo
  text: ExtractedText | null
  loading: boolean
  preview: DocumentPreview | null
  previewLoading: boolean
  error: string | null
  onClose: () => void
  onDownload: () => void
}

const DOC_STYLES =
  'mx-auto max-h-[78vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-6 text-[13px] leading-6 text-slate-800 shadow-2xl ' +
  '[&_h1]:mb-3 [&_h1]:text-xl [&_h1]:font-bold [&_h2]:mb-2 [&_h2]:mt-4 [&_h2]:text-lg [&_h2]:font-semibold ' +
  '[&_h3]:mb-2 [&_h3]:mt-3 [&_h3]:font-semibold [&_p]:my-2 [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-6 ' +
  '[&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-6 [&_li]:my-1 [&_table]:my-3 [&_table]:w-full ' +
  '[&_table]:border-collapse [&_th]:border [&_th]:border-slate-300 [&_th]:bg-slate-100 [&_th]:p-1.5 ' +
  '[&_th]:text-left [&_td]:border [&_td]:border-slate-300 [&_td]:p-1.5 [&_strong]:font-semibold ' +
  '[&_a]:text-cyan-700 [&_a]:underline'

/**
 * Faithful DOCX preview: docx-preview renders the document with its own fonts,
 * sizes, indents, tab stops and tables (no lossy HTML conversion). No extra
 * frame around the sheet — the white page sits directly on the dark backdrop,
 * like an image preview.
 */
function DocxPreview({ data }: { data: ArrayBuffer }): JSX.Element {
  const container = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const node = container.current
    if (!node) {
      return undefined
    }
    node.innerHTML = ''
    renderAsync(data, node, node, {
      className: 'docx',
      inWrapper: true,
      ignoreWidth: false,
      ignoreHeight: false,
      breakPages: true,
    }).catch(() => {
      // Keep the dialog usable; the download button still works.
    })
    return () => {
      node.innerHTML = ''
    }
  }, [data])
  return (
    <div className="mx-auto max-h-[88vh] w-full max-w-[1200px] overflow-auto p-2 [&_.docx-wrapper]:mx-auto [&_.docx-wrapper]:my-0 [&_.docx-wrapper]:shadow-2xl [&_.docx-wrapper]:rounded-sm">
      <div ref={container} className="docx-preview" />
    </div>
  )
}

/**
 * Lightweight attachment lightbox: a compact pill (name, size, download, close)
 * floats over a dimmed blurred backdrop; the picture/document itself sits
 * frameless in the middle. Editing (image/diagram/doc) is a separate mode and
 * is not implied here.
 */
export function AttachmentViewerDialog({
  open,
  file,
  text,
  loading,
  preview,
  previewLoading,
  error,
  onClose,
  onDownload,
}: AttachmentViewerDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const [tab, setTab] = useState<'doc' | 'text'>('doc')
  const hasText = Boolean(text?.text)
  const isImage = preview?.kind === 'image'
  const showTextToggle = !isImage && hasText

  useEffect(() => {
    if (!open) {
      return undefined
    }
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
      }
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = previousOverflow
    }
  }, [open, onClose])

  if (!open) {
    return null
  }

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex flex-col items-center gap-3 bg-black/60 p-3 backdrop-blur-md sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
      role="dialog"
      aria-modal="true"
      aria-label={file.name}
    >
      {/* Compact pill: file identity + actions. */}
      <div className="flex w-full max-w-3xl shrink-0 items-center gap-2 rounded-full border border-white/10 bg-black/50 px-3 py-1.5 text-white shadow-lg backdrop-blur">
        <FileTypeIcon name={file.name} mime={file.mime} className="text-white/80" />
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{file.name}</span>
        <span className="hidden shrink-0 text-[11px] text-white/60 sm:inline">
          {formatFileSize(file.size_bytes)}
        </span>
        {showTextToggle ? (
          <button
            type="button"
            onClick={() => setTab((current) => (current === 'doc' ? 'text' : 'doc'))}
            aria-pressed={tab === 'text'}
            title={t('attach.viewerTabText')}
            className={cn(
              'hidden shrink-0 items-center gap-1 rounded-full px-2 py-1 text-[11px] transition-colors hover:bg-white/10 sm:inline-flex',
              tab === 'text' ? 'text-accent-soft' : 'text-white/70',
            )}
          >
            <EyeIcon className="h-3.5 w-3.5" />
            {tab === 'text' ? t('attach.viewerTabDocument') : t('attach.viewerTabText')}
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDownload}
          aria-label={t('attach.viewerDownload')}
          title={t('attach.viewerDownload')}
          className="shrink-0 rounded-full p-1.5 text-white/80 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ArrowDownIcon className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label={t('common.close')}
          title={t('common.close')}
          className="shrink-0 rounded-full p-1.5 text-white/80 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <CloseIcon className="h-4 w-4" />
        </button>
      </div>

      {/* Frameless content on the blurred backdrop. */}
      <div
        className="flex min-h-0 w-full flex-1 items-center justify-center overflow-auto"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) {
            onClose()
          }
        }}
      >
        {isImage ? (
          previewLoading ? (
            <p className="text-sm text-white/70">{t('attach.viewerPreviewLoading')}</p>
          ) : preview && preview.kind === 'image' ? (
            <img
              src={preview.url}
              alt={file.name}
              className="max-h-full max-w-full rounded-lg shadow-2xl"
            />
          ) : (
            <p className="text-sm text-white/70">{t('attach.viewerPreviewUnavailable')}</p>
          )
        ) : tab === 'doc' ? (
          previewLoading ? (
            <p className="text-sm text-white/70">{t('attach.viewerPreviewLoading')}</p>
          ) : preview === null || preview.kind === 'none' ? (
            loading ? (
              <p className="text-sm text-white/70">{t('attach.viewerLoading')}</p>
            ) : hasText && text ? (
              <div className="mx-auto w-full max-w-3xl space-y-2">
                <p className="rounded-lg bg-black/40 px-3 py-2 text-[11px] leading-4 text-white/70">
                  {t('attach.viewerTextFallback')}
                </p>
                {text.redactions > 0 ? (
                  <p className="text-[11px] text-amber-200/90">
                    {t('attach.viewerRedactions', { count: text.redactions })}
                  </p>
                ) : null}
                <pre className="max-h-[72vh] overflow-auto whitespace-pre-wrap break-words rounded-xl bg-black/50 p-4 text-[12px] leading-5 text-white/90 shadow-2xl">
                  {text.text}
                </pre>
              </div>
            ) : (
              <p className="text-sm text-white/70">{t('attach.viewerPreviewUnavailable')}</p>
            )
          ) : preview.kind === 'docx' ? (
            <DocxPreview data={preview.data} />
          ) : preview.kind === 'pdf' ? (
            <iframe
              title={file.name}
              src={preview.url}
              className="h-full max-h-[80vh] w-full max-w-3xl rounded-lg bg-white shadow-2xl"
            />
          ) : (
            <div
              className={DOC_STYLES}
              // Sanitized with DOMPurify in buildDocumentPreview.
              dangerouslySetInnerHTML={{ __html: preview.html }}
            />
          )
        ) : loading ? (
          <p className="text-sm text-white/70">{t('attach.viewerLoading')}</p>
        ) : error ? (
          <p role="alert" className="text-sm text-red-300">
            {error}
          </p>
        ) : hasText && text ? (
          <div className="mx-auto w-full max-w-3xl space-y-2">
            <p className="rounded-lg bg-black/40 px-3 py-2 text-[11px] leading-4 text-white/70">
              {t('attach.viewerAnonymizedNote')}
            </p>
            {text.redactions > 0 ? (
              <p className="text-[11px] text-amber-200/90">
                {t('attach.viewerRedactions', { count: text.redactions })}
              </p>
            ) : null}
            <pre className="max-h-[72vh] overflow-auto whitespace-pre-wrap break-words rounded-xl bg-black/50 p-4 text-[12px] leading-5 text-white/90 shadow-2xl">
              {text.text}
            </pre>
          </div>
        ) : (
          <p className="text-sm text-white/70">{t('attach.viewerUnavailable')}</p>
        )}
      </div>
    </div>,
    document.body,
  )
}
