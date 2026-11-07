/**
 * Pure decision logic for the diagnostics auto-refresh loop, kept free of
 * DOM/React so it is unit-testable without a browser. The page maps these
 * decisions onto setInterval + a visibilitychange listener.
 */

export interface ShouldAutoRefreshParams {
  /** Whether auto-refresh is enabled (user may pause/resume). */
  running: boolean
  /** Whether the document is currently visible. */
  visible: boolean
  /** Whether a fetch is already in flight (guard against overlapping requests). */
  inFlight: boolean
  /** Timestamp of the last completed fetch, in ms. 0 when none yet. */
  lastRunAt: number
  /** Current time, in ms. */
  now: number
  /** Refresh interval, in ms. */
  periodMs: number
}

/**
 * True when a refresh should fire right now. Covers the periodic interval,
 * the immediate refresh on returning to a visible tab (elapsed time has grown
 * past the period while hidden), pause (running off) and hidden-tab pause.
 */
export function shouldAutoRefresh(params: ShouldAutoRefreshParams): boolean {
  if (!params.running || !params.visible || params.inFlight) {
    return false
  }
  return params.now - params.lastRunAt >= params.periodMs
}

export interface NextRefreshDelayParams {
  running: boolean
  visible: boolean
  lastRunAt: number
  now: number
  periodMs: number
}

/** Milliseconds until the next refresh is due, or null while paused. */
export function nextRefreshDelay(params: NextRefreshDelayParams): number | null {
  if (!params.running || !params.visible) {
    return null
  }
  if (params.lastRunAt === 0) {
    return 0
  }
  return Math.max(0, params.lastRunAt + params.periodMs - params.now)
}