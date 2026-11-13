import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractedText, WorkspaceFile } from '../../api/types'
import { workspaceApi } from '../../api/endpoints'
import {
  buildDocumentPreview,
  revokePreview,
  type DocumentPreview,
} from '../../lib/documentPreview'
import { AttachmentViewerDialog } from '../chat/AttachmentViewerDialog'

interface WorkspaceFilePreviewerProps {
  projectId: string
  file: WorkspaceFile | null
  onClose: () => void
  onDownload: (file: WorkspaceFile) => void
}

/**
 * Rich document preview for a project file, matching the chat attachment
 * viewer: renders DOCX (docx-preview), PDF, images, spreadsheets and draw.io
 * faithfully, plus the anonymised extracted text tab. Legacy `.doc` gets the
 * exact `.docx` render from the server (LibreOffice) with a wvHtml fallback.
 */
export function WorkspaceFilePreviewer({
  projectId,
  file,
  onClose,
  onDownload,
}: WorkspaceFilePreviewerProps): JSX.Element | null {
  const { t } = useTranslation()
  const [text, setText] = useState<ExtractedText | null>(null)
  const [loadingText, setLoadingText] = useState(false)
  const [preview, setPreview] = useState<DocumentPreview | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!file) {
      setText(null)
      setError(null)
      return
    }
    let alive = true
    setLoadingText(true)
    setError(null)
    setText(null)
    workspaceApi
      .extractedText(projectId, file.id)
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
  }, [file, projectId, t])

  useEffect(() => {
    if (!file) {
      setPreview(null)
      return
    }
    const current = file
    let alive = true
    let made: DocumentPreview | null = null
    const ext = current.name.split('.').pop()?.toLowerCase() ?? ''
    setLoadingPreview(true)
    setPreview(null)

    const load = async (): Promise<DocumentPreview> => {
      // Legacy .doc: exact layout via server .doc -> .docx (LibreOffice), rendered
      // with docx-preview; falls back to the older wvHtml HTML render.
      if (ext === 'doc') {
        const docx = await workspaceApi.previewDocx(projectId, current.id)
        if (docx) {
          return { kind: 'docx', data: docx }
        }
      }
      const blob = await workspaceApi.download(projectId, current.id)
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
  }, [file, projectId])

  if (!file) {
    return null
  }

  return (
    <AttachmentViewerDialog
      open
      file={{ name: file.name, mime: file.mime, size_bytes: file.size_bytes }}
      text={text}
      loading={loadingText}
      preview={preview}
      previewLoading={loadingPreview}
      error={error}
      onClose={onClose}
      onDownload={() => onDownload(file)}
    />
  )
}
