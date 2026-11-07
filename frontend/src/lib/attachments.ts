import type { WorkspaceFile } from '../api/types'

export interface AttachRequestBody {
  file_id: string
}

/** Builds the POST body for attaching a project file to a conversation. */
export function buildAttachRequest(fileId: string): AttachRequestBody {
  return { file_id: fileId }
}

/** True when the workspace file is already attached to this conversation. */
export function isAttached(files: WorkspaceFile[], fileId: string): boolean {
  return files.some((file) => file.id === fileId)
}

/**
 * Filters the project's files for the attach dialog by a free-text search.
 * Matches the file name or its path (case-insensitive).
 */
export function filterWorkspaceFiles(files: WorkspaceFile[], query: string): WorkspaceFile[] {
  const needle = query.trim().toLowerCase()
  if (!needle) {
    return files
  }
  return files.filter(
    (file) => file.name.toLowerCase().includes(needle) || file.path.toLowerCase().includes(needle),
  )
}
