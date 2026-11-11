import type { AttachmentRead, WorkspaceFile } from '../api/types'

/**
 * Device-level preference for the right-side chat files panel (open/closed).
 * Deliberately not scoped by user or chat: the decision was "per device".
 */
const CHAT_FILES_PANEL_KEY = 'synchro.chatFilesPanel.open'

export function chatFilesPanelStorageKey(): string {
  return CHAT_FILES_PANEL_KEY
}

/** Read the panel preference, defaulting to closed. */
export function readChatFilesPanelOpen(fallback = false): boolean {
  try {
    const raw = window.localStorage.getItem(CHAT_FILES_PANEL_KEY)
    return raw === null ? fallback : raw === '1'
  } catch {
    // Private mode or a disabled storage must not break the panel.
    return fallback
  }
}

export function writeChatFilesPanelOpen(open: boolean): void {
  try {
    window.localStorage.setItem(CHAT_FILES_PANEL_KEY, open ? '1' : '0')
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
