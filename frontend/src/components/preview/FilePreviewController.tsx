import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractedText } from '../../api/types'
import {
  buildDocumentPreview,
  revokePreview,
  type DocumentPreview,
} from '../../lib/documentPreview'
import {
  getCachedBytes,
  getCachedText,
  setCachedBytes,
  setCachedText,
} from '../../lib/previewCache'
import { AttachmentViewerDialog, type ViewerFileInfo } from '../chat/AttachmentViewerDialog'

/** Characters requested per text page (Viewer-load P1.3). */
export const TEXT_PAGE_SIZE = 20000

export interface PreviewFile extends ViewerFileInfo {
  id: string
}

interface FilePreviewControllerProps {
  file: PreviewFile
  /** Stable cache key: `att:<conversationId>:<attachmentId>` or `ws:<projectId>:<fileId>`. */
  cacheKey: string
  loadBytes: () => Promise<ArrayBuffer>
  loadText: (offset: number, limit: number) => Promise<ExtractedText>
  onClose: () => void
  onDownload: () => void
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
  loadBytes,
  loadText,
  onClose,
  onDownload,
}: FilePreviewControllerProps): JSX.Element {
  const { t } = useTranslation()
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  const isLegacyDoc = ext === 'doc'

  // Keep the latest loaders in refs so effect dependencies stay stable.
  const loadBytesRef = useRef(loadBytes)
  loadBytesRef.current = loadBytes
  const loadTextRef = useRef(loadText)
  loadTextRef.current = loadText

  const [preview, setPreview] = useState<DocumentPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(true)
  const [text, setText] = useState<ExtractedText | null>(() => getCachedText(cacheKey) ?? null)
  const [textLoading, setTextLoading] = useState(false)
  const [textLoadingMore, setTextLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const textRequestedRef = useRef(getCachedText(cacheKey) != null)

  // Preview: legacy .doc is text-only; everything else renders from bytes that
  // are cached so a second open never downloads the file again.
  useEffect(() => {
    let alive = true
    let made: DocumentPreview | null = null
    setPreviewLoading(true)
    setPreview(null)
    const load = async (): Promise<DocumentPreview> => {
      if (isLegacyDoc) {
        return { kind: 'none' }
      }
      let bytes = getCachedBytes(cacheKey)
      if (!bytes) {
        bytes = await loadBytesRef.current()
        setCachedBytes(cacheKey, bytes)
      }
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
  }, [cacheKey, file.name, isLegacyDoc])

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
    setTextLoading(true)
    setError(null)
    loadTextRef
      .current(0, TEXT_PAGE_SIZE)
      .then((page) => {
        setCachedText(cacheKey, page)
        setText(page)
      })
      .catch(() => setError(t('attach.viewerError')))
      .finally(() => setTextLoading(false))
  }, [cacheKey, t])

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

  return (
    <AttachmentViewerDialog
      open
      file={{ name: file.name, mime: file.mime, size_bytes: file.size_bytes }}
      text={text}
      loading={textLoading}
      loadingMore={textLoadingMore}
      hasMore={hasMore}
      preview={preview}
      previewLoading={previewLoading}
      error={error}
      onClose={onClose}
      onDownload={onDownload}
      onRequestText={ensureText}
      onLoadMore={loadMore}
    />
  )
}
