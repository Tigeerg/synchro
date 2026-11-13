import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import DOMPurify from 'dompurify'
import type { AttachmentRead, ExtractedText } from '../../api/types'
import { attachmentsApi } from '../../api/endpoints'
import {
  buildDocumentPreview,
  revokePreview,
  type DocumentPreview,
} from '../../lib/documentPreview'
import { AttachmentViewerDialog } from './AttachmentViewerDialog'

interface AttachmentViewerProps {
  conversationId: string
  attachment: AttachmentRead | null
  onClose: () => void
  onDownload: (attachment: AttachmentRead) => void
}

/**
 * Loads the rendered document (DOCX→HTML, PDF/images natively) and the
 * anonymised extracted text (what the model receives) for an attached file.
 */
export function AttachmentViewer({
  conversationId,
  attachment,
  onClose,
  onDownload,
}: AttachmentViewerProps): JSX.Element {
  const { t } = useTranslation()
  const [text, setText] = useState<ExtractedText | null>(null)
  const [loadingText, setLoadingText] = useState(false)
  const [preview, setPreview] = useState<DocumentPreview | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!attachment) {
      setText(null)
      setError(null)
      return
    }
    let alive = true
    setLoadingText(true)
    setError(null)
    setText(null)
    attachmentsApi
      .text(conversationId, attachment.id)
      .then((result) => {
        if (alive) setText(result)
      })
      .catch(() => {
        if (alive) setError(t('attach.viewerError'))
      })
      .finally(() => {
        if (alive) setLoadingText(false)
      })
    return () => {
      alive = false
    }
  }, [attachment, conversationId, t])

  useEffect(() => {
    if (!attachment) {
      setPreview(null)
      return
    }
    const current = attachment
    let alive = true
    let made: DocumentPreview | null = null
    const ext = current.name.split('.').pop()?.toLowerCase() ?? ''
    setLoadingPreview(true)
    setPreview(null)

    const load = async (): Promise<DocumentPreview> => {
      // Legacy .doc: exact layout via server .doc -> .docx (LibreOffice), rendered
      // with docx-preview; falls back to the older wvHtml HTML render.
      if (ext === 'doc') {
        const docx = await attachmentsApi.previewDocx(conversationId, current.id)
        if (docx) {
          return { kind: 'docx', data: docx }
        }
        const html = await attachmentsApi.previewHtml(conversationId, current.id)
        if (html) {
          return { kind: 'html', html: DOMPurify.sanitize(html) }
        }
      }
      const blob = await attachmentsApi.download(conversationId, current.id)
      return buildDocumentPreview(blob, current.name)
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
        if (alive) setPreview({ kind: 'none' })
      })
      .finally(() => {
        if (alive) setLoadingPreview(false)
      })
    return () => {
      alive = false
      if (made) revokePreview(made)
    }
  }, [attachment, conversationId])

  if (!attachment) {
    return <></>
  }

  return (
    <AttachmentViewerDialog
      open
      file={{ name: attachment.name, mime: attachment.mime, size_bytes: attachment.size_bytes }}
      text={text}
      loading={loadingText}
      preview={preview}
      previewLoading={loadingPreview}
      error={error}
      onClose={onClose}
      onDownload={() => onDownload(attachment)}
    />
  )
}