import { claimClientSearch, submitClientSearchResult } from '../api/clientSearch'
import { runBrowserSearch } from './browserSearch'

const WORKERS = 3
const CLAIM_WAIT_SECONDS = 1.5
const ERROR_BACKOFF_MS = 1200

function abortableSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve()
      return
    }
    const timer = globalThis.setTimeout(() => {
      signal.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    const onAbort = (): void => {
      globalThis.clearTimeout(timer)
      resolve()
    }
    signal.addEventListener('abort', onAbort, { once: true })
  })
}

async function runWorker(signal: AbortSignal): Promise<void> {
  while (!signal.aborted) {
    try {
      const task = await claimClientSearch(CLAIM_WAIT_SECONDS, signal)
      if (!task) {
        continue
      }
      let results: Awaited<ReturnType<typeof runBrowserSearch>> = []
      let error: string | null = null
      try {
        results = await runBrowserSearch(task.query, task.limit, signal)
      } catch (caught) {
        error = caught instanceof Error ? caught.message : 'browser search failed'
      }
      if (signal.aborted) {
        break
      }
      try {
        await submitClientSearchResult(task.id, results, error, signal)
      } catch {
        // The request may have expired while the search was running; ignore.
      }
    } catch {
      if (signal.aborted) {
        break
      }
      await abortableSleep(ERROR_BACKOFF_MS, signal)
    }
  }
}

/**
 * Start the web client's search fallback workers. While any worker is
 * long-polling, the server knows a client is online and may delegate a search
 * when its own server-side search chain failed. Returns a stop function.
 */
export function startClientSearchWorkers(): () => void {
  const controller = new AbortController()
  for (let index = 0; index < WORKERS; index += 1) {
    void runWorker(controller.signal)
  }
  return () => controller.abort()
}
