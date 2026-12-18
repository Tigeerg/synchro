import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createPortal } from 'react-dom'
import { renderAsync } from 'docx-preview'
import type { ExtractedText, LineRange } from '../../api/types'
import type { DocumentPreview } from '../../lib/documentPreview'
import { formatFileSize } from '../../lib/workspaceFiles'
import { cn } from '../../lib/cn'
import {
  ArrowDownIcon,
  CloseIcon,
  DownloadIcon,
  EyeIcon,
  FileIcon,
  ImageIcon,
  PencilIcon,
  RefreshIcon,
} from '../ui/Icons'
import { FileTypeIcon } from '../ui/FileTypeIcon'
import { CodeSheet } from '../preview/CodeSheet'
import { SheetViewer } from '../preview/SheetViewer'
import { Markdown } from './Markdown'

/** Minimal file identity the preview dialog needs (attachment or workspace file). */
export interface ViewerFileInfo {
  name: string
  mime?: string
  size_bytes: number
}

/** Diagram round-trip state (D5) surfaced onto the header pill. */
export interface ViewerDiagramInfo {
  /** The attachment has a canonical model on the server. */
  hasModel: boolean
  /** A `.drawio` source is available (model or raw user-uploaded file). */
  canEditSource: boolean
  /** Round-trip replace is enabled (only when a canonical model exists). */
  canReplace: boolean
  busy: boolean
  note: string | null
  error: string | null
}

export interface ViewerDiagramActions {
  openInDrawio: () => void
  uploadReplace: (file: File) => void
  downloadDrawio: () => void
  exportPng: () => void
  exportPdf: () => void
}

interface AttachmentViewerDialogProps {
  open: boolean
  file: ViewerFileInfo
  /** Cited line range to focus once line navigation is implemented (5.5c). */
  initialLines?: LineRange
  text: ExtractedText | null
  loading: boolean
  preview: DocumentPreview | null
  previewLoading: boolean
  error: string | null
  onClose: () => void
  onDownload: () => void
  /** More text pages are available (P1.3). */
  hasMore?: boolean
  /** A text page is currently loading. */
  loadingMore?: boolean
  /** Fetch the text lazily (called when the "Text" tab is opened). */
  onRequestText?: () => void
  /** Load the next text page. */
  onLoadMore?: () => void
  /**
   * Set when the shown text is the raw file source because extraction did not
   * produce text (`failed` / `pending` / `unsupported`). Renders a status note.
   */
  rawTextStatus?: 'failed' | 'pending' | 'unsupported' | null
  /** Resolve relative images inside a Markdown preview. */
  resolveImage?: (raw: string) => Promise<string | null>
  /** Open a relative link that points at another project file. */
  openLink?: (href: string) => boolean
  /** Diagram Edit/Export toolbar state (D5); omit to hide it. */
  diagram?: ViewerDiagramInfo
  diagramActions?: ViewerDiagramActions
}

/**
 * Inner sheet for zoomable diagram previews: same look as the document sheet but
 * the outer scroll container owns overflow, so the SVG can be grown by width for
 * zoom (transform-scale would clip and not extend the scroll area).
 */
const DOC_INNER =
  'mx-auto w-full rounded-sm bg-white p-4 text-[13px] leading-6 text-slate-800 shadow-2xl ' +
  '[&_svg]:mx-auto [&_svg]:block [&_svg]:h-auto [&_svg]:w-full'

const MAX_CITATION_PAGE_LOADS = 5


/**
 * Faithful DOCX preview: docx-preview renders the document with its own fonts,
 * sizes, indents, tab stops and tables (no lossy HTML conversion). No extra
 * frame around the sheet — the white page sits directly on the dark backdrop,
 * like an image preview (the `.synchro-docx` styles strip docx-preview's gray
 * wrapper).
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
    <div className="synchro-docx mx-auto max-h-[88vh] w-full max-w-[1200px] overflow-auto p-1">
      <div ref={container} className="docx-preview" />
    </div>
  )
}

/**
 * Plain text on a white sheet (legacy `.doc` and other non-renderable files):
 * the precomputed text sits on a clean white page over the blurred backdrop.
 */
function TextSheet({
  text,
  hasMore,
  loadingMore,
  onLoadMore,
  highlight,
}: {
  text: ExtractedText
  hasMore?: boolean
  loadingMore?: boolean
  onLoadMore?: () => void
  highlight?: LineRange
}): JSX.Element {
  const { t } = useTranslation()
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!highlight || !containerRef.current) {
      return
    }
    const first = containerRef.current.querySelector<HTMLElement>('[data-cited="true"]')
    first?.scrollIntoView?.({ block: 'center' })
  }, [highlight?.start, highlight?.end, text.text])

  const loadMoreButton =
    hasMore && onLoadMore ? (
      <div className="mt-5 flex justify-center">
        <button
          type="button"
          onClick={onLoadMore}
          disabled={loadingMore}
          className="rounded-full border border-slate-300 px-4 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 disabled:cursor-wait disabled:opacity-50"
        >
          {loadingMore ? t('attach.viewerPreviewLoading') : t('attach.viewerLoadMore')}
        </button>
      </div>
    ) : null

  if (!highlight) {
    return (
      <div className="max-h-[84vh] w-full overflow-auto rounded-sm bg-white px-8 py-7 shadow-2xl sm:px-12">
        <pre className="whitespace-pre-wrap break-words font-sans text-[13px] leading-6 text-slate-800">
          {text.text}
        </pre>
        {loadMoreButton}
      </div>
    )
  }

  const lines = (text.text ?? '').split('\n')
  const start = Math.max(1, highlight.start)
  const end = Math.min(lines.length, highlight.end)
  return (
    <div
      ref={containerRef}
      className="max-h-[84vh] w-full overflow-auto rounded-sm bg-white px-4 py-5 shadow-2xl sm:px-8"
    >
      <div className="font-sans text-[13px] leading-6 text-slate-800">
        {lines.map((line, index) => {
          const lineNo = index + 1
          const cited = lineNo >= start && lineNo <= end
          return (
            <div
              key={lineNo}
              data-line={lineNo}
              data-cited={cited ? 'true' : undefined}
              aria-current={cited ? 'true' : undefined}
              className={cn(
                'flex gap-3 rounded-sm px-1 text-[13px] leading-6 text-slate-800',
                cited && 'bg-amber-100 ring-1 ring-inset ring-amber-300/70',
              )}
            >
              <span
                aria-hidden="true"
                className="w-9 shrink-0 select-none text-right font-mono text-[11px] leading-6 text-slate-400"
              >
                {lineNo}
              </span>
              <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">{line || ' '}</span>
            </div>
          )
        })}
      </div>
      {loadMoreButton}
    </div>
  )
}

/**
 * Diagram Edit/Export controls for the viewer pill (D5): open the `.drawio` in
 * the draw.io cloud editor, upload an edited `.drawio`, download the editable
 * source, and export the current SVG natively to PNG/PDF. Round-trip replace
 * (upload) is only enabled when the server has a canonical model.
 */
function DiagramToolbar({
  diagram,
  actions,
}: {
  diagram: ViewerDiagramInfo
  actions: ViewerDiagramActions
}): JSX.Element {
  const { t } = useTranslation()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const buttonClass =
    'inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-1 text-[11px] text-white/80 ' +
    'transition-colors hover:bg-white/10 hover:text-white disabled:cursor-wait disabled:opacity-50 ' +
    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent'
  return (
    <>
      <div className="flex items-center gap-1" role="toolbar" aria-label={t('attach.diagramToolbar')}>
        {diagram.canEditSource ? (
          <>
            <button
              type="button"
              onClick={actions.openInDrawio}
              disabled={diagram.busy}
              title={t('attach.diagramEditTitle')}
              className={buttonClass}
            >
              <PencilIcon className="h-3.5 w-3.5" />
              <span className="hidden md:inline">{t('attach.diagramEdit')}</span>
            </button>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={diagram.busy || !diagram.canReplace}
              title={
                diagram.canReplace
                  ? t('attach.diagramUploadTitle')
                  : t('attach.diagramUploadDisabled')
              }
              className={buttonClass}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".drawio,.dio"
                className="hidden"
                onChange={(event) => {
                  const file = event.currentTarget.files?.[0]
                  if (file && diagram.canReplace) {
                    actions.uploadReplace(file)
                  }
                  event.currentTarget.value = ''
                }}
              />
              <RefreshIcon className="h-3.5 w-3.5" />
              <span className="hidden md:inline">{t('attach.diagramUpload')}</span>
            </button>
            <button
              type="button"
              onClick={actions.downloadDrawio}
              disabled={diagram.busy}
              title={t('attach.diagramDownloadTitle')}
              className={buttonClass}
            >
              <DownloadIcon className="h-3.5 w-3.5" />
              <span className="hidden md:inline">{t('attach.diagramDownload')}</span>
            </button>
          </>
        ) : null}
        <button
          type="button"
          onClick={actions.exportPng}
          disabled={diagram.busy}
          title={t('attach.diagramPngTitle')}
          className={buttonClass}
        >
          <ImageIcon className="h-3.5 w-3.5" />
          <span className="hidden md:inline">{t('attach.diagramPng')}</span>
        </button>
        <button
          type="button"
          onClick={actions.exportPdf}
          disabled={diagram.busy}
          title={t('attach.diagramPdfTitle')}
          className={buttonClass}
        >
          <FileIcon className="h-3.5 w-3.5" />
          <span className="hidden md:inline">{t('attach.diagramPdf')}</span>
        </button>
      </div>
      {diagram.note ? (
        <span className="text-[11px] text-emerald-300">{diagram.note}</span>
      ) : diagram.error ? (
        <span className="text-[11px] text-red-300">{diagram.error}</span>
      ) : null}
    </>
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
  initialLines,
  text,
  loading,
  preview,
  previewLoading,
  error,
  onClose,
  onDownload,
  hasMore = false,
  loadingMore = false,
  onRequestText,
  onLoadMore,
  rawTextStatus = null,
  resolveImage,
  openLink,
  diagram,
  diagramActions,
}: AttachmentViewerDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const [tab, setTab] = useState<'doc' | 'text'>('doc')
  // Zoom applies to HTML previews (diagrams). 1 = fit width (default); the SVG
  // is emitted with width=100% so it fits the dialog like the compact preview.
  const [zoom, setZoom] = useState(1)
  const hasText = Boolean(text?.text)
  const isImage = preview?.kind === 'image'
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  const isSvgImage = isImage && ext === 'svg'
  // The text tab is offered for any renderable document; loading it is lazy
  // (P1.2) so opening the doc tab makes no text request.
  const showTextToggle = !isImage && preview?.kind !== 'none'
  const isHtmlPreview = preview?.kind === 'html'
  // Unified zoom for both formats: the `.drawio` preview (html) and a model
  // `.svg` (image) scale the same way.
  const showZoom = isHtmlPreview || isSvgImage
  const citedLines = initialLines && !isImage ? initialLines : undefined
  const citedRangeLabel = citedLines
    ? citedLines.start === citedLines.end
      ? String(citedLines.start)
      : `${citedLines.start}–${citedLines.end}`
    : null
  const textLineCount = text?.text ? text.text.split('\n').length : 0
  const loadAttemptsRef = useRef(0)
  const rawTextNotice = rawTextStatus
    ? t('attach.viewerRawTextNotice', { status: t(`attach.status.${rawTextStatus}`) })
    : null
  const citationBadge =
    citedLines && citedRangeLabel ? (
      <p
        data-cited-lines={citedRangeLabel}
        className="rounded-full border border-amber-300/60 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800"
      >
        {t('attach.viewerCitedLines', { range: citedRangeLabel })}
      </p>
    ) : null

  // Reset zoom whenever a different file is opened.
  useEffect(() => {
    setZoom(1)
  }, [file.name, open])

  // Reset the automatic page-load budget for a new file/citation.
  useEffect(() => {
    loadAttemptsRef.current = 0
  }, [file.name, open, initialLines?.start, initialLines?.end])

  // A cited document opens directly on the Text tab once its preview is known;
  // images and preview-less files keep their default presentation.
  useEffect(() => {
    if (!open) {
      setTab('doc')
      return
    }
    if (!initialLines) {
      setTab('doc')
      return
    }
    if (preview === null) {
      return
    }
    if (preview.kind === 'image' || preview.kind === 'none') {
      setTab('doc')
      return
    }
    setTab('text')
  }, [open, file.name, initialLines?.start, initialLines?.end, preview])

  // Lazy text: fetch when the user first opens the "Text" tab.
  useEffect(() => {
    if (tab === 'text' && !hasText && !loading && !error) {
      onRequestText?.()
    }
  }, [tab, hasText, loading, error, onRequestText])

  // Long documents: fetch following text pages until the cited range is
  // available (bounded), then TextSheet highlights and scrolls to it.
  useEffect(() => {
    if (!open || !citedLines || !hasMore || !onLoadMore || loadingMore || !hasText) {
      return
    }
    if (citedLines.end <= textLineCount) {
      return
    }
    if (loadAttemptsRef.current >= MAX_CITATION_PAGE_LOADS) {
      return
    }
    loadAttemptsRef.current += 1
    onLoadMore()
  }, [
    open,
    citedLines?.start,
    citedLines?.end,
    hasMore,
    onLoadMore,
    loadingMore,
    hasText,
    textLineCount,
  ])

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
      data-initial-lines={initialLines ? `${initialLines.start}-${initialLines.end}` : undefined}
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
      <div className="flex w-full max-w-3xl shrink-0 flex-wrap items-center gap-2 rounded-full border border-white/10 bg-black/50 px-3 py-1.5 text-white shadow-lg backdrop-blur">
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
        {diagram && diagramActions ? (
          <>
            <span className="hidden h-4 w-px shrink-0 bg-white/20 sm:block" aria-hidden="true" />
            <DiagramToolbar diagram={diagram} actions={diagramActions} />
          </>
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

      {/* Frameless content on the blurred backdrop. `items-start` keeps tall
       * documents reachable from the top (centering clips them above the
       * scroll origin). */}
      <div
        className="flex min-h-0 w-full flex-1 items-start justify-center overflow-auto"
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
            isSvgImage ? (
              <div className="flex h-full w-full items-start justify-center overflow-auto">
                {/* A transparent SVG needs a sheet: on the dark backdrop its
                 * white strokes and light fills disappear (BUG-038). */}
                <div
                  className="mx-auto rounded-lg bg-white p-3 shadow-2xl"
                  style={{ width: `${zoom * 100}%` }}
                >
                  <img
                    src={preview.url}
                    alt={file.name}
                    className="h-auto w-full rounded-sm"
                  />
                </div>
              </div>
            ) : (
              <img
                src={preview.url}
                alt={file.name}
                className="m-auto max-h-full max-w-full rounded-lg shadow-2xl"
              />
            )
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
              <div className="mx-auto flex w-full max-w-[820px] flex-col items-center gap-2">
                {citationBadge}
                {rawTextNotice ? (
                  <p className="text-[11px] text-amber-200/90">{rawTextNotice}</p>
                ) : text.redactions > 0 ? (
                  <p className="text-[11px] text-amber-200/90">
                    {t('attach.viewerRedactions', { count: text.redactions })}
                  </p>
                ) : null}
                <TextSheet
                  text={text}
                  hasMore={hasMore}
                  loadingMore={loadingMore}
                  onLoadMore={onLoadMore}
                  highlight={citedLines}
                />
              </div>
            ) : (
              <p className="text-sm text-white/70">{t('attach.viewerPreviewUnavailable')}</p>
            )
          ) : preview.kind === 'markdown' ? (
            <div className="m-auto w-full max-w-[820px]">
              <div className={`${DOC_INNER} doc-markdown`}>
                {/* react-markdown renders no raw HTML; URLs use the default sanitizer. */}
                <Markdown
                  content={preview.text}
                  resolveImage={resolveImage}
                  openLink={openLink}
                  detectCode
                />
              </div>
            </div>
          ) : preview.kind === 'sheet' ? (
            <SheetViewer data={preview.data} />
          ) : preview.kind === 'code' ? (
            <div className="mx-auto flex w-full max-w-[1100px] flex-col items-center gap-2">
              {rawTextNotice ? (
                <p className="text-[11px] text-amber-200/90">{rawTextNotice}</p>
              ) : null}
              <CodeSheet text={preview.text} language={preview.language} name={file.name} />
            </div>
          ) : preview.kind === 'docx' ? (
            <DocxPreview data={preview.data} />
          ) : preview.kind === 'pdf' ? (
            <iframe
              title={file.name}
              src={preview.url}
              className="h-full max-h-[80vh] w-full max-w-3xl rounded-lg bg-white shadow-2xl"
            />
          ) : (
            <div className="flex h-full w-full items-start justify-center overflow-auto">
              <div className="mx-auto" style={{ width: `${zoom * 100}%` }}>
                <div
                  className={DOC_INNER}
                  // Sanitized with DOMPurify in buildDocumentPreview.
                  dangerouslySetInnerHTML={{ __html: preview.html }}
                />
              </div>
            </div>
          )
        ) : loading ? (
          <p className="text-sm text-white/70">{t('attach.viewerLoading')}</p>
        ) : error ? (
          <p role="alert" className="text-sm text-red-300">
            {error}
          </p>
        ) : hasText && text ? (
          <div className="mx-auto flex w-full max-w-[820px] flex-col items-center gap-2">
            {citationBadge}
            <p className="text-[11px] text-white/60">
              {rawTextNotice ?? t('attach.viewerAnonymizedNote')}
            </p>
            {!rawTextNotice && text.redactions > 0 ? (
              <p className="text-[11px] text-amber-200/90">
                {t('attach.viewerRedactions', { count: text.redactions })}
              </p>
            ) : null}
            <TextSheet
              text={text}
              hasMore={hasMore}
              loadingMore={loadingMore}
              onLoadMore={onLoadMore}
              highlight={citedLines}
            />
          </div>
        ) : (
          <p className="text-sm text-white/70">{t('attach.viewerUnavailable')}</p>
        )}
      </div>

      {/* Bottom-centred zoom bar for diagram/HTML previews (like OpenCode). */}
      {showZoom && tab === 'doc' && !previewLoading ? (
        <div
          className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-full border border-white/10 bg-black/60 px-2 py-1 text-white shadow-lg backdrop-blur"
          role="group"
          aria-label={t('attach.viewerZoom')}
        >
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.5, Math.round((z - 0.25) * 100) / 100))}
            disabled={zoom <= 0.5}
            title={t('attach.viewerZoomOut')}
            aria-label={t('attach.viewerZoomOut')}
            className="rounded-full px-2 py-0.5 text-sm leading-none text-white/80 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-40"
          >
            −
          </button>
          <button
            type="button"
            onClick={() => setZoom(1)}
            title={t('attach.viewerZoomReset')}
            className="min-w-[3.2rem] rounded-full px-1 py-0.5 text-center text-[11px] font-medium text-white/80 transition-colors hover:bg-white/10 hover:text-white"
          >
            {Math.round(zoom * 100)}%
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(3, Math.round((z + 0.25) * 100) / 100))}
            disabled={zoom >= 3}
            title={t('attach.viewerZoomIn')}
            aria-label={t('attach.viewerZoomIn')}
            className="rounded-full px-2 py-0.5 text-sm leading-none text-white/80 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-40"
          >
            +
          </button>
        </div>
      ) : null}
    </div>,
    document.body,
  )
}
