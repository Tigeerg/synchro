import type { ExtractPolicy, ExtractStatus } from '../api/types'

/** Interval between extraction status polls while a file is pending. */
export const EXTRACT_POLL_INTERVAL_MS = 2000
/** Hard ceiling: stop polling once this much time has passed since it started. */
export const EXTRACT_POLL_DURATION_MS = 30000
/** Composer attachment-status polling interval (conversation attachments). */
export const ATTACHMENT_POLL_INTERVAL_MS = 2500
/** Ceiling for composer attachment-status polling before we surface "stuck". */
export const ATTACHMENT_POLL_DURATION_MS = 40000
/** Characters shown before the text preview collapses behind "show more". */
export const EXTRACT_PREVIEW_MAX = 4000

function isTerminal(status: ExtractStatus): boolean {
  return status === 'ready' || status === 'failed' || status === 'unsupported'
}

/** Whether the status still needs polling (still pending). */
export function shouldPollExtract(status: ExtractStatus): boolean {
  return status === 'pending'
}

/** True once the extraction reached a final state and no more polling is needed. */
export function isExtractFinished(status: ExtractStatus): boolean {
  return isTerminal(status)
}

/** Result of deciding whether to keep polling and which deadline to keep. */
export interface PollPlan {
  /** Absolute deadline (ms) to keep in the component ref, or null when idle. */
  deadline: number | null
  /** Whether a poll tick should run right now. */
  shouldPoll: boolean
}

/**
 * Decides the next poll step from a possibly-existing deadline and whether any
 * file is still pending. The deadline is strictly monotonic: once started it
 * never moves, so effect restarts or list refreshes cannot extend the ceiling.
 */
export function nextPollPlan(
  hasPending: boolean,
  currentDeadline: number | null,
  now: number,
): PollPlan {
  if (!hasPending) {
    return { deadline: null, shouldPoll: false }
  }
  if (currentDeadline !== null && now >= currentDeadline) {
    // Window expired: keep the deadline as a marker and stop polling. The status
    // stays pending and the user can refresh manually.
    return { deadline: currentDeadline, shouldPoll: false }
  }
  return {
    deadline: currentDeadline ?? now + EXTRACT_POLL_DURATION_MS,
    shouldPoll: true,
  }
}

/** Maps a raw status to the i18n catalog key for its row label. */
export function extractStatusKey(status: ExtractStatus): string {
  switch (status) {
    case 'pending':
      return 'extract.status.pending'
    case 'ready':
      return 'extract.status.ready'
    case 'failed':
      return 'extract.status.failed'
    case 'unsupported':
      return 'extract.status.unsupported'
  }
}

/** Maps a policy name to its i18n catalog key (display label). */
export function extractPolicyKey(policy: ExtractPolicy): string {
  switch (policy) {
    case 'secrets':
      return 'extract.policy_secrets'
    case 'strict':
      return 'extract.policy_strict'
    case 'pii':
      return 'extract.policy_pii'
  }
}

/**
 * Clamps text to `max` trimmed characters, appending an ellipsis when it had to
 * be cut. Used by the text preview and for safe display of very long documents.
 */
export function truncateText(text: string, max = EXTRACT_PREVIEW_MAX): string {
  const trimmed = text.trim()
  if (trimmed.length <= max) {
    return trimmed
  }
  return `${trimmed.slice(0, max)}…`
}