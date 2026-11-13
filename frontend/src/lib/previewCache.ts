import type { ExtractedText } from '../api/types'

/**
 * Session-scoped cache for the document viewer (P1.2). Re-opening the same file
 * must not re-download its bytes or re-fetch its text. Entries are keyed by a
 * stable viewer key (`att:<conversationId>:<attachmentId>` /
 * `ws:<projectId>:<fileId>`). Memory is bounded by clearing the map when it
 * grows past a small cap.
 */
const MAX_ENTRIES = 40

const bytesCache = new Map<string, ArrayBuffer>()
const textCache = new Map<string, ExtractedText>()

export function getCachedBytes(key: string): ArrayBuffer | undefined {
  return bytesCache.get(key)
}

export function setCachedBytes(key: string, bytes: ArrayBuffer): void {
  if (bytesCache.size >= MAX_ENTRIES) {
    bytesCache.clear()
  }
  bytesCache.set(key, bytes)
}

export function getCachedText(key: string): ExtractedText | undefined {
  return textCache.get(key)
}

export function setCachedText(key: string, text: ExtractedText): void {
  if (textCache.size >= MAX_ENTRIES) {
    textCache.clear()
  }
  textCache.set(key, text)
}

/** Test helper: drop every cached entry. */
export function clearPreviewCache(): void {
  bytesCache.clear()
  textCache.clear()
}
