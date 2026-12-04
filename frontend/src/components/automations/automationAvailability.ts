import { ApiError } from '../../api/errors'

/** Session-wide availability: unknown until the first probe answers. */
type Availability = 'unknown' | 'available' | 'unavailable'

/**
 * Automations are an opt-in server feature: while it is off every request
 * answers `404`. Remember the first answer for the session so we probe at most
 * once and hide every entry point when disabled (soft gating, no error spam).
 */
let status: Availability = 'unknown'

/** The cached availability, or `'unknown'` before the first probe. */
export function automationsStatus(): Availability {
  return status
}

/** True once the server has told us the feature is disabled for this session. */
export function automationsUnavailable(): boolean {
  return status === 'unavailable'
}

/** Remember that automations are available so we do not probe again. */
export function setAutomationsAvailable(): void {
  status = 'available'
}

/** Remember that the server disabled automations, hiding all entry points. */
export function markAutomationsUnavailable(): void {
  status = 'unavailable'
}

/** A `404` from an automations endpoint means the feature is disabled. */
export function isAutomationsNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

/** Test-only: forget the cached decision between cases. */
export function resetAutomationsAvailability(): void {
  status = 'unknown'
}
