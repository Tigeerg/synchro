import type { WorkspaceFile } from '../../api/types'
import { workspaceApi } from '../../api/endpoints'
import { FilePreviewController } from '../preview/FilePreviewController'

interface WorkspaceFilePreviewerProps {
  projectId: string
  file: WorkspaceFile | null
  onClose: () => void
  onDownload: (file: WorkspaceFile) => void
}

/**
 * Opens a project file in the shared document viewer (same as chat attachments).
 * Data loading, caching and pagination live in `FilePreviewController`.
 */
export function WorkspaceFilePreviewer({
  projectId,
  file,
  onClose,
  onDownload,
}: WorkspaceFilePreviewerProps): JSX.Element | null {
  if (!file) {
    return null
  }
  return (
    <FilePreviewController
      file={{
        id: file.id,
        name: file.name,
        mime: file.mime,
        size_bytes: file.size_bytes,
        extractStatus: file.extract_status,
      }}
      cacheKey={`ws:${projectId}:${file.id}`}
      loadBytes={() => workspaceApi.download(projectId, file.id).then((b) => b.arrayBuffer())}
      loadText={(offset, limit) => workspaceApi.extractedText(projectId, file.id, { offset, limit })}
      onClose={onClose}
      onDownload={() => onDownload(file)}
    />
  )
}
