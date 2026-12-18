import { useCallback, useEffect, useRef } from 'react'
import type { LineRange, WorkspaceFile } from '../../api/types'
import { workspaceApi } from '../../api/endpoints'
import { imageMimeFor } from '../../lib/documentPreview'
import { resolveRelativeFile } from '../../lib/workspaceFiles'
import { FilePreviewController } from '../preview/FilePreviewController'

interface WorkspaceFilePreviewerProps {
  projectId: string
  file: WorkspaceFile | null
  /** All project files, used to resolve relative images inside Markdown. */
  files?: WorkspaceFile[]
  /** Cited line range to focus once line navigation is implemented (5.5c). */
  initialLines?: LineRange
  /** Open another project file linked from the current document. */
  onOpenFile?: (file: WorkspaceFile) => void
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
  files = [],
  initialLines,
  onOpenFile,
  onClose,
  onDownload,
}: WorkspaceFilePreviewerProps): JSX.Element | null {
  // Blob URLs made for images referenced by a Markdown document.
  const urlsRef = useRef(new Map<string, string>())
  const objectUrls = urlsRef.current
  const filePath = file?.path ?? ''
  const fileId = file?.id ?? ''

  useEffect(() => {
    const urls = urlsRef.current
    return () => {
      for (const url of urls.values()) {
        URL.revokeObjectURL(url)
      }
      urls.clear()
    }
  }, [projectId])

  const resolveImage = useCallback(
    async (raw: string): Promise<string | null> => {
      // External images are already usable as-is.
      if (/^(https?:\/\/|data:image\/)/i.test(raw)) {
        return raw
      }
      if (!filePath) {
        return null
      }
      const target = resolveRelativeFile(filePath, raw, files)
      if (!target) {
        return null
      }
      const cached = objectUrls.get(target.id)
      if (cached) {
        return cached
      }
      const blob = await workspaceApi.download(projectId, target.id)
      // The download endpoint serves `application/octet-stream`; browsers refuse
      // to render an SVG blob without `image/svg+xml` (BUG-041).
      const mime = imageMimeFor(target.name)
      const typed = mime && blob.type !== mime ? new Blob([blob], { type: mime }) : blob
      const url = URL.createObjectURL(typed)
      objectUrls.set(target.id, url)
      return url
    },
    [filePath, files, objectUrls, projectId],
  )

  const openLink = useCallback(
    (href: string): boolean => {
      if (!onOpenFile || !filePath) {
        return false
      }
      const target = resolveRelativeFile(filePath, href, files)
      if (!target) {
        return false
      }
      onOpenFile(target)
      return true
    },
    [filePath, files, onOpenFile],
  )

  if (!file) {
    return null
  }
  return (
    <FilePreviewController
      key={fileId}
      file={{
        id: file.id,
        name: file.name,
        mime: file.mime,
        size_bytes: file.size_bytes,
        extractStatus: file.extract_status,
        path: file.path,
      }}
      cacheKey={`ws:${projectId}:${file.id}`}
      initialLines={initialLines}
      loadBytes={() => workspaceApi.download(projectId, file.id).then((b) => b.arrayBuffer())}
      loadText={(offset, limit) => workspaceApi.extractedText(projectId, file.id, { offset, limit })}
      loadSheet={() => workspaceApi.sheet(projectId, file.id)}
      resolveImage={resolveImage}
      openLink={openLink}
      onClose={onClose}
      onDownload={() => onDownload(file)}
    />
  )
}
