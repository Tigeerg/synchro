import type { AttachmentRead } from '../../api/types'
import { attachmentsApi } from '../../api/endpoints'
import { FilePreviewController } from '../preview/FilePreviewController'

interface AttachmentViewerProps {
  conversationId: string
  attachment: AttachmentRead | null
  onClose: () => void
  onDownload: (attachment: AttachmentRead) => void
}

/**
 * Opens a chat attachment in the shared document viewer. Data loading, caching
 * and pagination live in `FilePreviewController`.
 */
export function AttachmentViewer({
  conversationId,
  attachment,
  onClose,
  onDownload,
}: AttachmentViewerProps): JSX.Element {
  if (!attachment) {
    return <></>
  }
  return (
    <FilePreviewController
      file={{
        id: attachment.id,
        name: attachment.name,
        mime: attachment.mime,
        size_bytes: attachment.size_bytes,
      }}
      cacheKey={`att:${conversationId}:${attachment.id}`}
      loadBytes={() => attachmentsApi.download(conversationId, attachment.id).then((b) => b.arrayBuffer())}
      loadText={(offset, limit) =>
        attachmentsApi.text(conversationId, attachment.id, { offset, limit })
      }
      onClose={onClose}
      onDownload={() => onDownload(attachment)}
    />
  )
}
