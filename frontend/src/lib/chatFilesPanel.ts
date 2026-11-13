import type { AttachmentRead, WorkspaceFile } from '../api/types'

/**
 * Per-chat preference for the right-side chat files panel (open/closed), kept
 * in localStorage per conversation so switching chats restores each chat's own
 * layout and a chat without files (e.g. Flow) never inherits another's state.
 */
const CHAT_FILES_PANEL_PREFIX = 'synchro.chatFilesPanel.open'

export function chatFilesPanelStorageKey(conversationId: string | null): string {
  return conversationId
    ? `${CHAT_FILES_PANEL_PREFIX}:${conversationId}`
    : CHAT_FILES_PANEL_PREFIX
}

/** Read the panel preference for a chat, defaulting to closed. */
export function readChatFilesPanelOpen(
  conversationId: string | null,
  fallback = false,
): boolean {
  try {
    const raw = window.localStorage.getItem(chatFilesPanelStorageKey(conversationId))
    return raw === null ? fallback : raw === '1'
  } catch {
    // Private mode or a disabled storage must not break the panel.
    return fallback
  }
}

export function writeChatFilesPanelOpen(conversationId: string | null, open: boolean): void {
  try {
    window.localStorage.setItem(chatFilesPanelStorageKey(conversationId), open ? '1' : '0')
  } catch {
    // Private mode or a disabled storage must not break the panel.
  }
}

/** Case-insensitive substring match on the file name or its path. */
export function matchesFileFilter(query: string, name: string, path: string): boolean {
  const needle = query.trim().toLowerCase()
  if (!needle) {
    return true
  }
  return name.toLowerCase().includes(needle) || path.toLowerCase().includes(needle)
}

export function filterWorkspaceFiles(files: WorkspaceFile[], query: string): WorkspaceFile[] {
  return files.filter((file) => matchesFileFilter(query, file.name, file.path))
}

export function filterAttachments(attachments: AttachmentRead[], query: string): AttachmentRead[] {
  return attachments.filter((attachment) =>
    matchesFileFilter(query, attachment.name, attachment.path),
  )
}
