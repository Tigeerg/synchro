import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractedText, LineRange, SheetViewerData } from '../../api/types'
import {
  buildDocumentPreview,
  compressDrawioCloud,
  decodeTextPreview,
  downloadBlob,
  isTextLikeFile,
  revokePreview,
  serializeSvgToPng,
  svgToPdfBlob,
  type DocumentPreview,
} from '../../lib/documentPreview'
import {
  getCachedBytes,
  getCachedSheet,
  getCachedText,
  setCachedBytes,
  setCachedSheet,
  setCachedText,
} from '../../lib/previewCache'
import { AttachmentViewerDialog, type ViewerFileInfo } from '../chat/AttachmentViewerDialog'

/** Characters requested per text page (Viewer-load P1.3). */
export const TEXT_PAGE_SIZE = 20000

export interface PreviewFile extends ViewerFileInfo {
  id: string
  /** Extraction status; `ready` means the server already has the text. */
  extractStatus?: string | null
  /** Logical project path, used to resolve relative links inside Markdown. */
  path?: string
}

/** Statuses that mean "no extracted text" and enable the raw-text fallback. */
function rawStatusOf(
  status: string | null | undefined,
): 'failed' | 'pending' | 'unsupported' | null {
  if (status === 'failed' || status === 'pending') {
    return status
  }
  if (status === 'unsupported' || status === 'none') {
    return 'unsupported'
  }
  // `ready` or unknown: the server text is the source of truth.
  return null
}

/**
 * Round-trip editing for a canonical diagram attachment (D5). When provided
 * and the file is a diagram (`.drawio`/`.dio`/`.svg`), the viewer shows the
 * Edit/Export toolbar and prefers the freshly regenerated SVG over cached bytes
 * so on-screen edits are reflected immediately.
 */
export interface DiagramEditSource {
  /** Probe whether the attachment has a canonical model (404 → `false`). */
  hasModel: () => Promise<boolean>
  /** Fresh SVG regenerated from the model (image/svg+xml). */
  svg: () => Promise<string>
  /** The editable `.drawio` source XML. */
  drawio: () => Promise<string>
  /** Replace the diagram from a `.drawio` edit; resolves on success. */
  replace: (drawio: string) => Promise<void>
  /**
   * Server-side PNG/PDF export (BUG-022). When provided, the PNG/PDF toolbar
   * buttons download the rendered file from the server instead of the fragile
   * client-side canvas render; without it the client fallback is used.
   */
  exportFile?: (format: 'png' | 'pdf') => Promise<Blob>
}

function isDiagramFile(name: string): boolean {
  const ext = name.split('.').pop()?.toLowerCase() ?? ''
  return ext === 'drawio' || ext === 'dio' || ext === 'svg'
}

/** Server table viewer covers XLSX and CSV; ODS/XLS stay on the client fallback. */
function isServerSheetFile(name: string): boolean {
  const ext = name.split('.').pop()?.toLowerCase() ?? ''
  return ext === 'xlsx' || ext === 'csv'
}

function baseExportName(name: string): string {
  return name.replace(/\.[^.]+$/, '')
}

interface FilePreviewControllerProps {
  file: PreviewFile
  /** Stable cache key: `att:<conversationId>:<attachmentId>` or `ws:<projectId>:<fileId>`. */
  cacheKey: string
  /** Cited line range to focus once the viewer supports line navigation (5.5c). */
  initialLines?: LineRange
  loadBytes: () => Promise<ArrayBuffer>
  loadText: (offset: number, limit: number) => Promise<ExtractedText>
  onClose: () => void
  onDownload: () => void
  /** Resolve a relative image path from a Markdown document to a usable URL. */
  resolveImage?: (raw: string) => Promise<string | null>
  /** Open a relative link to another project file (returns true if handled). */
  openLink?: (href: string) => boolean
  /** When set, shows the Edit/Export toolbar for diagram attachments (D5). */
  diagram?: DiagramEditSource
  /** Server table view (XLSX/CSV); on failure the client preview is the fallback. */
  loadSheet?: () => Promise<SheetViewerData>
}

/**
 * Shared data controller for the document viewer (P1.2/P1.3): loads the
 * rendered preview (bytes cached per file), fetches the anonymised text lazily
 * (only when needed) in pages, and seeds everything from a session cache so
 * re-opening a file makes no new requests.
 */
export function FilePreviewController({
  file,
  cacheKey,
  initialLines,
  loadBytes,
  loadText,
  onClose,
  onDownload,
  resolveImage,
  openLink,
  diagram,
  loadSheet,
}: FilePreviewControllerProps): JSX.Element {
  const { t } = useTranslation()
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  const isLegacyDoc = ext === 'doc'
  const isDiagram = Boolean(diagram) && isDiagramFile(file.name)
  const isSheet = isServerSheetFile(file.name)

  // Keep the latest loaders in refs so effect dependencies stay stable.
  const loadBytesRef = useRef(loadBytes)
  loadBytesRef.current = loadBytes
  const loadTextRef = useRef(loadText)
  loadTextRef.current = loadText
  const diagramRef = useRef(diagram)
  diagramRef.current = diagram
  const loadSheetRef = useRef(loadSheet)
  loadSheetRef.current = loadSheet

  const [preview, setPreview] = useState<DocumentPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(true)
  const [text, setText] = useState<ExtractedText | null>(() => getCachedText(cacheKey) ?? null)
  const [textLoading, setTextLoading] = useState(false)
  const [textLoadingMore, setTextLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Shown when the dialog falls back to the file's own text (BUG-036).
  const [rawTextStatus, setRawTextStatus] = useState<'failed' | 'pending' | 'unsupported' | null>(
    null,
  )
  const textRequestedRef = useRef(getCachedText(cacheKey) != null)
  const rawStatus = rawStatusOf(file.extractStatus)
  const canFallback = rawStatus !== null && isTextLikeFile(file.name, file.mime)
  // Raw bytes of the attached source, so a model-less user `.drawio` can still
  // be opened/downloaded without re-fetching the file.
  const rawBytesRef = useRef<ArrayBuffer | null>(null)
  // Diagram round-trip state (D5).
  const [diagramHasModel, setDiagramHasModel] = useState(false)
  const [diagramBusy, setDiagramBusy] = useState(false)
  const [diagramNote, setDiagramNote] = useState<string | null>(null)
  const [diagramError, setDiagramError] = useState<string | null>(null)

  // Reset diagram state when switching to another file.
  useEffect(() => {
    rawBytesRef.current = null
    setDiagramHasModel(false)
    setDiagramNote(null)
    setDiagramError(null)
    setDiagramBusy(false)
    setRawTextStatus(null)
  }, [cacheKey, file.name])

  // Preview: legacy .doc is text-only; a model diagram regenerates fresh from
  // /diagram/svg so edits show immediately; everything else renders from bytes
  // that are cached so a second open never downloads the file again.
  useEffect(() => {
    let alive = true
    let made: DocumentPreview | null = null
    setPreviewLoading(true)
    setPreview(null)
    const load = async (): Promise<DocumentPreview> => {
      if (isLegacyDoc) {
        return { kind: 'none' }
      }
      if (isSheet && loadSheetRef.current) {
        const cachedSheet = getCachedSheet(cacheKey)
        if (cachedSheet) {
          return { kind: 'sheet', data: cachedSheet }
        }
        try {
          const sheet = await loadSheetRef.current()
          setCachedSheet(cacheKey, sheet)
          return { kind: 'sheet', data: sheet }
        } catch {
          // Server table view unavailable → keep the existing client preview.
        }
      }
      const source = diagramRef.current
      if (source && isDiagram) {
        let hasModel = false
        try {
          hasModel = await source.hasModel()
        } catch {
          // Network error probing the model: edit is unavailable, but the raw
          // bytes may still preview fine for a user-uploaded .drawio.
          hasModel = false
        }
        if (alive) {
          setDiagramHasModel(hasModel)
        }
        if (hasModel) {
          return { kind: 'html', html: await source.svg() }
        }
      }
      let bytes = getCachedBytes(cacheKey)
      if (!bytes) {
        bytes = await loadBytesRef.current()
        setCachedBytes(cacheKey, bytes)
      }
      rawBytesRef.current = bytes
      return buildDocumentPreview(new Blob([bytes]), file.name)
    }
    load()
      .then((result) => {
        made = result
        if (alive) {
          setPreview(result)
        } else {
          revokePreview(result)
        }
      })
      .catch(() => {
        if (alive) {
          setPreview({ kind: 'none' })
        }
      })
      .finally(() => {
        if (alive) {
          setPreviewLoading(false)
        }
      })
    return () => {
      alive = false
      if (made) {
        revokePreview(made)
      }
    }
  }, [cacheKey, file.name, isLegacyDoc, isDiagram, isSheet])

  const ensureText = useCallback(() => {
    if (textRequestedRef.current) {
      return
    }
    textRequestedRef.current = true
    const cached = getCachedText(cacheKey)
    if (cached) {
      setText(cached)
      return
    }

    // Fallback: decode the file's own bytes when extraction produced no text
    // (failed / pending / unsupported). Keeps the viewer usable (BUG-036).
    const loadRaw = async (): Promise<boolean> => {
      if (!canFallback || !rawStatus) {
        return false
      }
      try {
        let bytes = getCachedBytes(cacheKey)
        if (!bytes) {
          bytes = await loadBytesRef.current()
          setCachedBytes(cacheKey, bytes)
        }
        const raw = decodeTextPreview(bytes)
        if (raw === null) {
          return false
        }
        const page: ExtractedText = {
          status: rawStatus,
          text: raw,
          redactions: 0,
          policy: 'secrets',
          meta: { raw: true, has_more: false },
          error: null,
        }
        setCachedText(cacheKey, page)
        setText(page)
        setRawTextStatus(rawStatus)
        return true
      } catch {
        return false
      }
    }

    setTextLoading(true)
    setError(null)
    if (rawStatus) {
      void loadRaw()
        .then((ok) => {
          if (!ok) {
            setError(t('attach.viewerError'))
          }
        })
        .finally(() => setTextLoading(false))
      return
    }
    loadTextRef
      .current(0, TEXT_PAGE_SIZE)
      .then(async (page) => {
        // Defensive: the status may differ from the list snapshot (a failed
        // extraction can finish as `failed` after the row was rendered).
        if ((!page.text || page.status !== 'ready') && canFallback && rawStatusOf(page.status)) {
          setRawTextStatus(rawStatusOf(page.status))
          const ok = await loadRaw()
          if (ok) {
            return
          }
          setRawTextStatus(null)
        }
        setCachedText(cacheKey, page)
        setText(page)
      })
      .catch(() => setError(t('attach.viewerError')))
      .finally(() => setTextLoading(false))
  }, [cacheKey, canFallback, rawStatus, t])

  // When the doc tab itself shows plain text (legacy .doc / unsupported), the
  // text is the main content — load it automatically. For renderable documents
  // it stays lazy until the user opens the "Text" tab.
  useEffect(() => {
    if (preview?.kind === 'none') {
      ensureText()
    }
  }, [preview, ensureText])

  const loadMore = useCallback(() => {
    if (textLoadingMore) {
      return
    }
    const offset = text?.text?.length ?? 0
    setTextLoadingMore(true)
    loadTextRef
      .current(offset, TEXT_PAGE_SIZE)
      .then((page) => {
        setText((current) => {
          const merged: ExtractedText = current
            ? { ...page, text: `${current.text ?? ''}${page.text ?? ''}` }
            : page
          setCachedText(cacheKey, merged)
          return merged
        })
      })
      .catch(() => {
        // Keep what we already have; the user can retry by re-opening.
      })
      .finally(() => setTextLoadingMore(false))
  }, [cacheKey, text, textLoadingMore])

  const hasMore = text?.meta?.has_more === true

  // A code sheet is read from the file bytes, not from the extracted text: when
  // extraction failed/was unsupported the note must say so (BUG-036/BUG-045).
  const shownRawStatus = rawTextStatus ?? (preview?.kind === 'code' ? rawStatus : null)

  // --- Diagram round-trip (D5) ----------------------------------------------

  // A `.drawio` source exists when the model provides it or the raw file itself
  // is a draw.io document (user-uploaded without a canonical model).
  const hasDrawioSource = Boolean(diagramRef.current) && isDiagram && !isLegacyDoc
  const canEditSource = hasDrawioSource && (diagramHasModel || ext === 'drawio' || ext === 'dio')
  const canReplace = hasDrawioSource && diagramHasModel

  const currentSvg = useCallback(async (): Promise<string | null> => {
    if (preview?.kind === 'html') {
      return preview.html
    }
    // A model-authored `.svg` is shown as an <img> (blob URL); fetch the text
    // so PNG/PDF export works for it too (unified with the .drawio preview).
    if (preview?.kind === 'image' && ext === 'svg') {
      const response = await fetch(preview.url)
      return await response.text()
    }
    return null
  }, [preview, ext])

  const rawDrawioText = useCallback(async (): Promise<string> => {
    if (ext !== 'drawio' && ext !== 'dio') {
      throw new Error('no-drawio-source')
    }
    let bytes = rawBytesRef.current
    if (!bytes) {
      bytes = await loadBytesRef.current()
      rawBytesRef.current = bytes
    }
    return new TextDecoder().decode(bytes)
  }, [ext])

  const openInDrawio = useCallback(async () => {
    const source = diagramRef.current
    if (!source || !canEditSource) {
      return
    }
    setDiagramBusy(true)
    setDiagramNote(null)
    setDiagramError(null)
    try {
      const xml = diagramHasModel ? await source.drawio() : await rawDrawioText()
      // Open the diagram EXACTLY as stored: do NOT pass a `layout` option — that
      // tells draw.io to run its own auto-layout on open, which rearranges nodes
      // and re-routes edges (the "draw.io rebuilds the scheme" bug). The XML we
      // send already carries explicit coordinates + waypoints + exit/entry.
      const url = compressDrawioCloud(xml)
      window.open(url, '_blank')
    } catch {
      setDiagramError(t('attach.diagramError'))
    } finally {
      setDiagramBusy(false)
    }
  }, [canEditSource, diagramHasModel, rawDrawioText, t])

  const uploadReplace = useCallback(
    async (file: File) => {
      const source = diagramRef.current
      if (!source || !canReplace) {
        return
      }
      setDiagramBusy(true)
      setDiagramNote(null)
      setDiagramError(null)
      try {
        await source.replace(await file.text())
        const svg = await source.svg()
        setPreview({ kind: 'html', html: svg })
        setDiagramHasModel(true)
        setDiagramNote(t('attach.diagramSaved'))
      } catch {
        setDiagramError(t('attach.diagramError'))
      } finally {
        setDiagramBusy(false)
      }
    },
    [canReplace, t],
  )

  const downloadDrawio = useCallback(async () => {
    const source = diagramRef.current
    if (!source || !canEditSource) {
      return
    }
    setDiagramBusy(true)
    setDiagramNote(null)
    setDiagramError(null)
    try {
      const xml = diagramHasModel ? await source.drawio() : await rawDrawioText()
      downloadBlob(
        new Blob([xml], { type: 'application/vnd.jgraph.mxfile' }),
        `${baseExportName(file.name)}.drawio`,
      )
    } catch {
      setDiagramError(t('attach.diagramError'))
    } finally {
      setDiagramBusy(false)
    }
  }, [canEditSource, diagramHasModel, file.name, rawDrawioText, t])

  const exportPng = useCallback(async () => {
    setDiagramBusy(true)
    setDiagramError(null)
    try {
      if (diagramRef.current?.exportFile) {
        const png = await diagramRef.current.exportFile('png')
        downloadBlob(png, `${baseExportName(file.name)}.png`)
        return
      }
      const svg = await currentSvg()
      if (!svg) {
        return
      }
      const png = await serializeSvgToPng(svg)
      downloadBlob(png, `${baseExportName(file.name)}.png`)
    } catch {
      setDiagramError(t('attach.diagramExportError'))
    } finally {
      setDiagramBusy(false)
    }
  }, [currentSvg, file.name, t])

  const exportPdf = useCallback(async () => {
    setDiagramBusy(true)
    setDiagramError(null)
    try {
      if (diagramRef.current?.exportFile) {
        const pdf = await diagramRef.current.exportFile('pdf')
        downloadBlob(pdf, `${baseExportName(file.name)}.pdf`)
        return
      }
      const svg = await currentSvg()
      if (!svg) {
        return
      }
      const pdf = await svgToPdfBlob(svg)
      downloadBlob(pdf, `${baseExportName(file.name)}.pdf`)
    } catch {
      setDiagramError(t('attach.diagramExportError'))
    } finally {
      setDiagramBusy(false)
    }
  }, [currentSvg, file.name, t])

  const diagramProps = hasDrawioSource
    ? {
        hasModel: diagramHasModel,
        canEditSource,
        canReplace,
        busy: diagramBusy,
        note: diagramNote,
        error: diagramError,
      }
    : undefined

  return (
    <AttachmentViewerDialog
      open
      file={{ name: file.name, mime: file.mime, size_bytes: file.size_bytes }}
      initialLines={initialLines}
      text={text}
      loading={textLoading}
      loadingMore={textLoadingMore}
      hasMore={hasMore}
      preview={preview}
      previewLoading={previewLoading}
      error={error}
      rawTextStatus={shownRawStatus}
      resolveImage={resolveImage}
      openLink={openLink}
      diagram={diagramProps}
      diagramActions={
        hasDrawioSource
          ? { openInDrawio, uploadReplace, downloadDrawio, exportPng, exportPdf }
          : undefined
      }
      onClose={onClose}
      onDownload={onDownload}
      onRequestText={ensureText}
      onLoadMore={loadMore}
    />
  )
}
