import { ApiError } from '../../api/errors'

/**
 * Automations are an opt-in server feature: while it is off every request
 * answers `404`. Remember the first «off» answer for the session so we stop
 * probing and hide every entry point (soft gating, no error spam).
 */
let unavailable = false

/** True once the server has told us the feature is disabled for this session. */
export function automationsUnavailable(): boolean {
  return unavailable
}

/** Remember that the server disabled automations, hiding all entry points. */
export function markAutomationsUnavailable(): void {
  unavailable = true
}

/** A `404` from an automations endpoint means the feature is disabled. */
export function isAutomationsNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

/** Test-only: forget the cached «disabled» decision between cases. */
export function resetAutomationsAvailability(): void {
  unavailable = false
}
