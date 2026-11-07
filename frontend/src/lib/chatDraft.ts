/**
 * Per-user, per-chat composer draft kept in localStorage so typed-but-unsent
 * text survives switching chats or reloading. The pure helpers here are
 * unit-tested; the debounce and switch wiring lives in the chat page.
 */

export const CHAT_DRAFT_PREFIX = 'synchro.chatDraft'

/** How long (ms) a keystroke waits before the draft is written to storage. */
export const CHAT_DRAFT_DEBOUNCE_MS = 300

/** Per-user storage key. A null user (anonymous) maps to null so nothing leaks. */
export function chatDraftStorageKey(userId: string | null, chatId: string): string | null {
  if (!userId) {
    return null
  }
  return `${CHAT_DRAFT_PREFIX}:${chatId}:${userId}`
}

/** Read the saved draft for a chat, or an empty string when none is stored. */
export function readDraft(userId: string | null, chatId: string): string {
  const key = chatDraftStorageKey(userId, chatId)
  if (!key) {
    return ''
  }
  try {
    return window.localStorage.getItem(key) ?? ''
  } catch {
    // Private mode or a disabled storage must not break drafting.
    return ''
  }
}

/**
 * Persist a draft for a chat. An empty value removes the record so we never
 * accumulate junk keys for chats the user cleared or never actually typed in.
 */
export function writeDraft(userId: string | null, chatId: string, draft: string): void {
  const key = chatDraftStorageKey(userId, chatId)
  if (!key) {
    return
  }
  try {
    if (draft) {
      window.localStorage.setItem(key, draft)
    } else {
      window.localStorage.removeItem(key)
    }
  } catch {
    // Private mode or a disabled storage must not break drafting.
  }
}

/** Remove any saved draft for a chat (equivalent to writing an empty value). */
export function clearDraft(userId: string | null, chatId: string): void {
  writeDraft(userId, chatId, '')
}
