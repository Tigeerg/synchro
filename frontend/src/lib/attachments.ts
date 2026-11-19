import type { AttachmentRead, WorkspaceFile } from '../api/types'

export interface AttachRequestBody {
  file_id: string
}

/**
 * Groups attachments by the message they were sent with. Attachments that are
 * still free (`message_id` null/undefined) are not bound to any message and are
 * excluded from the map.
 */
export function attachmentsByMessage(
  attachments: AttachmentRead[],
): Record<string, AttachmentRead[]> {
  const map: Record<string, AttachmentRead[]> = {}
  for (const attachment of attachments) {
    const messageId = attachment.message_id
    if (!messageId) {
      continue
    }
    const bucket = map[messageId]
    if (bucket) {
      bucket.push(attachment)
    } else {
      map[messageId] = [attachment]
    }
  }
  return map
}

/** Attachments still free in the composer (not yet bound to a sent message). */
export function freeAttachments(attachments: AttachmentRead[]): AttachmentRead[] {
  // The hidden empty-folder marker must never appear as a composer chip.
  return attachments.filter(
    (attachment) => attachment.message_id == null && attachment.name !== '.keep',
  )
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
