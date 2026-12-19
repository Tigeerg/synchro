import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getPendingTool, listPendingTools, resolvePendingTool } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type { PendingToolAction, StreamToolEvent } from '../api/types'

/** Statuses worth restoring into the dialog after a reload. */
const ACTIONABLE = new Set(['pending', 'executing', 'unknown'])
const POLL_INTERVAL_MS = 2000
const TERMINAL_WAIT_MS = 30000
const RETRY_INITIAL_MS = 1000
const RETRY_MAX_MS = 30000

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

function fromEvent(event: StreamToolEvent): PendingToolAction | null {
  if (!event.pendingToolId) {
    return null
  }
  return {
    id: event.pendingToolId,
    skill_key: event.skill,
    summary: event.summary ?? '',
    arguments: event.arguments ?? {},
    status: 'pending',
    result: null,
    detail: null,
    created_at: new Date().toISOString(),
    started_at: null,
    resolved_at: null,
    already_resolved: false,
    conflict: false,
  }
}

function upsert(actions: PendingToolAction[], next: PendingToolAction): PendingToolAction[] {
  const index = actions.findIndex((action) => action.id === next.id)
  const copy = index === -1 ? [...actions, next] : actions.slice()
  if (index !== -1) {
    copy[index] = next
  }
  // FIFO: the dialog shows the oldest pending action first, including actions
  // restored from the list endpoint (which returns newest first).
  return copy.sort((left, right) => left.created_at.localeCompare(right.created_at))
}

export interface ToolConfirmationsApi {
  /** Oldest action first: the dialog shows `current`, then the next one. */
  actions: PendingToolAction[]
  current: PendingToolAction | null
  busy: boolean
  error: string | null
  /** Feed a `tool` SSE event that carries `pending_tool_id`. */
  add: (event: StreamToolEvent, chatId?: string) => void
  resolve: (
    approve: boolean,
    options?: { remember?: 'project' | 'conversation' | 'turn' },
  ) => Promise<void>
  dismiss: () => void
  refresh: () => Promise<void>
}

/**
 * Durable queue of confirmation actions for one chat (BUG-049).
 *
 * The stream can produce several `pending_tool_id` events; they are collected
 * here instead of overwriting a single slot. On mount and on every poll the
 * list endpoint restores actions after a reload. `resolve` never re-executes on
 * an error: it reads the stored action first, so a lost HTTP response cannot run
 * the command twice.
 */
export function useToolConfirmations(
  conversationId: string | null | undefined,
  onSettled?: () => Promise<void> | void,
): ToolConfirmationsApi {
  const [actions, setActions] = useState<PendingToolAction[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const actionsRef = useRef<PendingToolAction[]>(actions)
  const settledRef = useRef(onSettled)
  const conversationRef = useRef(conversationId)
  const dismissedRef = useRef<Set<string>>(new Set())
  const retryTimerRef = useRef<number | null>(null)
  const retryDelayRef = useRef(RETRY_INITIAL_MS)
  const loadRef = useRef<() => Promise<void>>(async () => {})
  actionsRef.current = actions
  settledRef.current = onSettled
  conversationRef.current = conversationId

  const clearRetry = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current)
      retryTimerRef.current = null
    }
  }, [])

  const scheduleRetry = useCallback(() => {
    if (retryTimerRef.current !== null) {
      return
    }
    const delay = retryDelayRef.current
    retryDelayRef.current = Math.min(delay * 2, RETRY_MAX_MS)
    retryTimerRef.current = window.setTimeout(() => {
      retryTimerRef.current = null
      void loadRef.current()
    }, delay)
  }, [])

  const apply = useCallback((next: PendingToolAction) => {
    setActions((current) => upsert(current, next))
  }, [])

  const load = useCallback(async (): Promise<void> => {
    if (!conversationId) {
      return
    }
    try {
      const items = await listPendingTools(
        conversationId,
        'pending,executing,unknown',
      )
      if (conversationRef.current !== conversationId) {
        return
      }
      setActions((current) => {
        let next = current
        for (const item of items) {
          if (dismissedRef.current.has(item.id)) {
            continue
          }
          const existing = next.find((action) => action.id === item.id)
          // Do not downgrade a locally known terminal result to a stale
          // executing/pending snapshot from an older list response.
          if (existing && !ACTIONABLE.has(existing.status) && ACTIONABLE.has(item.status)) {
            continue
          }
          next = upsert(next, item)
        }
        return next
      })

      // The list only returns actionable rows. When an action finishes between
      // two polls it disappears from the list; read locally known executing and
      // pending actions individually so their terminal result is not lost
      // (P1) and an external resolution is not mistaken for success.
      const listed = new Set(items.map((item) => item.id))
      const checks = [
        ...items.filter((item) => item.status === 'executing'),
        ...actionsRef.current.filter(
          (action) =>
            !listed.has(action.id) &&
            !dismissedRef.current.has(action.id) &&
            (action.status === 'executing' || action.status === 'pending'),
        ),
      ]
      const seen = new Set<string>()
      let fetchFailed = false
      for (const item of checks) {
        if (seen.has(item.id)) {
          continue
        }
        seen.add(item.id)
        let terminal = false
        try {
          const fresh = await getPendingTool(conversationId, item.id)
          if (conversationRef.current !== conversationId) {
            return
          }
          apply(fresh)
          terminal = !ACTIONABLE.has(fresh.status)
        } catch {
          // Keep the local state; retry the reconciliation with backoff.
          fetchFailed = true
        }
        if (terminal) {
          try {
            await settledRef.current?.()
          } catch {
            // A history refresh failure must not look like a list failure.
          }
        }
      }
      if (fetchFailed) {
        if (conversationRef.current === conversationId) {
          scheduleRetry()
        }
      } else {
        // A successful list is proof that the connection works again.
        clearRetry()
        retryDelayRef.current = RETRY_INITIAL_MS
      }
    } catch {
      // Offline or transient: keep whatever the stream already gave us and
      // retry with exponential backoff, capped at one attempt per 30 s.
      if (conversationRef.current === conversationId) {
        scheduleRetry()
      }
    }
  }, [apply, clearRetry, conversationId, scheduleRetry])
  loadRef.current = load

  useEffect(() => {
    clearRetry()
    dismissedRef.current.clear()
    retryDelayRef.current = RETRY_INITIAL_MS
    setActions([])
    setError(null)
    void load()
    return () => clearRetry()
  }, [conversationId, load, clearRetry])

  useEffect(() => {
    if (!conversationId) {
      return undefined
    }
    const timer = window.setInterval(() => {
      if (actionsRef.current.some((action) => action.status === 'executing')) {
        void load()
      }
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [conversationId, load])

  const add = useCallback((event: StreamToolEvent, chatId?: string) => {
    if (chatId && chatId !== conversationRef.current) {
      // A stream from a previous chat can still deliver events after a switch;
      // never put them into the current chat's queue.
      return
    }
    const action = fromEvent(event)
    if (!action || dismissedRef.current.has(action.id)) {
      return
    }
    setActions((current) => {
      const existing = current.find((item) => item.id === action.id)
      // A late duplicate event must not reset a terminal local result.
      return existing ? current : upsert(current, action)
    })
  }, [])

  const waitForTerminal = useCallback(
    async (action: PendingToolAction): Promise<PendingToolAction> => {
      let current = action
      const deadline = Date.now() + TERMINAL_WAIT_MS
      while (
        conversationId &&
        current.status === 'executing' &&
        conversationRef.current === conversationId &&
        Date.now() < deadline
      ) {
        await sleep(1000)
        try {
          current = await getPendingTool(conversationId, current.id)
          if (conversationRef.current !== conversationId) {
            return current
          }
          apply(current)
        } catch {
          // Keep polling until the deadline; the idempotent resolve/GET can
          // still recover the result afterwards.
        }
      }
      return current
    },
    [apply, conversationId],
  )

  const resolve = useCallback(
    async (
      approve: boolean,
      options?: { remember?: 'project' | 'conversation' | 'turn' },
    ): Promise<void> => {
      const pending = actionsRef.current[0]
      if (!conversationId || !pending || pending.status !== 'pending') {
        return
      }
      setBusy(true)
      setError(null)
      try {
        const resolved = options?.remember
          ? await resolvePendingTool(conversationId, pending.id, approve, options)
          : await resolvePendingTool(conversationId, pending.id, approve)
        const terminal = await waitForTerminal(resolved)
        if (conversationRef.current !== conversationId) {
          return
        }
        apply(terminal)
        if (!ACTIONABLE.has(terminal.status)) {
          await settledRef.current?.()
        }
      } catch (caught) {
        // The HTTP response may have been lost after the server executed the
        // action. Read the stored state instead of sending the decision again.
        try {
          const stored = await getPendingTool(conversationId, pending.id)
          if (conversationRef.current !== conversationId) {
            return
          }
          apply(stored)
          if (!ACTIONABLE.has(stored.status)) {
            await settledRef.current?.()
          } else if (stored.status === 'executing') {
            const terminal = await waitForTerminal(stored)
            if (conversationRef.current !== conversationId) {
              return
            }
            apply(terminal)
            if (!ACTIONABLE.has(terminal.status)) {
              await settledRef.current?.()
            }
          } else {
            setError(toUserMessage(caught))
          }
        } catch {
          if (conversationRef.current === conversationId) {
            setError(toUserMessage(caught))
          }
        }
      } finally {
        setBusy(false)
      }
    },
    [apply, conversationId, waitForTerminal],
  )

  const dismiss = useCallback(() => {
    const current = actionsRef.current[0]
    if (current?.status === 'unknown') {
      // Remember the acknowledgement for this chat view so the next poll does
      // not resurrect the same warning card immediately.
      dismissedRef.current.add(current.id)
    }
    setActions((currentActions) => currentActions.slice(1))
    setError(null)
  }, [])

  const current = actions[0] ?? null
  return useMemo(
    () => ({ actions, current, busy, error, add, resolve, dismiss, refresh: load }),
    [actions, add, busy, current, dismiss, error, load, resolve],
  )
}
