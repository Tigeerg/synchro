import type { AttachmentRead, LineRange } from '../../api/types'
import { attachmentsApi, diagramApi } from '../../api/endpoints'
import { ApiError } from '../../api/errors'
import { FilePreviewController } from '../preview/FilePreviewController'

interface AttachmentViewerProps {
  conversationId: string
  attachment: AttachmentRead | null
  initialLines?: LineRange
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
  initialLines,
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
        extractStatus: attachment.extract_status,
      }}
      cacheKey={`att:${conversationId}:${attachment.id}`}
      initialLines={initialLines}
      loadBytes={() => attachmentsApi.download(conversationId, attachment.id).then((b) => b.arrayBuffer())}
      loadText={(offset, limit) =>
        attachmentsApi.text(conversationId, attachment.id, { offset, limit })
      }
      loadSheet={() => attachmentsApi.sheet(conversationId, attachment.id)}
      diagram={{
        hasModel: () =>
          diagramApi
            .model(conversationId, attachment.id)
            .then(() => true)
            .catch((error: unknown) => {
              // 404 → the attachment has no canonical diagram model; any other
              // failure (network/5xx) is rethrown and handled by the viewer.
              if (error instanceof ApiError && error.status === 404) {
                return false
              }
              throw error
            }),
        svg: () => diagramApi.svg(conversationId, attachment.id),
        drawio: () => diagramApi.drawio(conversationId, attachment.id).then((blob) => blob.text()),
        replace: async (drawio: string) => {
          await diagramApi.replace(conversationId, attachment.id, { drawio })
        },
        exportFile: (format) => attachmentsApi.exportImage(conversationId, attachment.id, format),
      }}
      onClose={onClose}
      onDownload={() => onDownload(attachment)}
    />
  )
}
