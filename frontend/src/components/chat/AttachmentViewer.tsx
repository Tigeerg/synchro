import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AttachmentRead, ExtractedText } from '../../api/types'
import { attachmentsApi } from '../../api/endpoints'
import { AttachmentViewerDialog } from './AttachmentViewerDialog'

interface AttachmentViewerProps {
  conversationId: string
  attachment: AttachmentRead | null
  onClose: () => void
  onDownload: (attachment: AttachmentRead) => void
}

/**
 * Loads the anonymised extracted text (what the model actually receives) for an
 * attached file and shows it in a modal, with the original available to download.
 */
export function AttachmentViewer({
  conversationId,
  attachment,
  onClose,
  onDownload,
}: AttachmentViewerProps): JSX.Element {
  const { t } = useTranslation()
  const [text, setText] = useState<ExtractedText | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!attachment) {
      setText(null)
      setError(null)
      return
    }
    let alive = true
    setLoading(true)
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
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [attachment, conversationId, t])

  if (!attachment) {
    return <></>
  }

  return (
    <AttachmentViewerDialog
      open
      attachment={attachment}
      text={text}
      loading={loading}
      error={error}
      onClose={onClose}
      onDownload={() => onDownload(attachment)}
    />
  )
}
