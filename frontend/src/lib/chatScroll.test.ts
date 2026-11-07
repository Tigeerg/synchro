import { describe, expect, it } from 'vitest'
import {
  chatScrollStorageKey,
  restorePlan,
  shouldStickOnDraftSend,
  softRevealScrollTop,
  type ChatScrollPosition,
} from './chatScroll'

function position(overrides: Partial<ChatScrollPosition> = {}): ChatScrollPosition {
  return { anchorSequence: null, scrollTop: 0, savedAt: 0, ...overrides }
}

describe('chatScrollStorageKey', () => {
  it('scopes the key per chat and per user', () => {
    expect(chatScrollStorageKey('u1', 'c1')).toBe('synchro.chatScroll:c1:u1')
    expect(chatScrollStorageKey('u1', 'c2')).toBe('synchro.chatScroll:c2:u1')
    expect(chatScrollStorageKey('u2', 'c1')).not.toBe(chatScrollStorageKey('u1', 'c1'))
  })

  it('maps an anonymous user to null so nothing is saved', () => {
    expect(chatScrollStorageKey(null, 'c1')).toBeNull()
  })
})

describe('restorePlan', () => {
  it('returns bottom when there is no saved position', () => {
    expect(restorePlan(null, new Set())).toEqual({ kind: 'bottom' })
  })

  it('prefers the anchor when its sequence is loaded', () => {
    const saved = position({ anchorSequence: 7, scrollTop: 500 })
    expect(restorePlan(saved, new Set([7, 8, 9]))).toEqual({ kind: 'anchor', sequence: 7 })
  })

  it('falls back to scrollTop when the anchor is not loaded', () => {
    const saved = position({ anchorSequence: 7, scrollTop: 420 })
    expect(restorePlan(saved, new Set([1, 2, 3]))).toEqual({ kind: 'scrollTop', scrollTop: 420 })
  })

  it('falls back to bottom when position has no anchor and no scrollTop', () => {
    expect(restorePlan(position(), new Set([1, 2]))).toEqual({ kind: 'bottom' })
  })

  it('ignores a zero scrollTop (means top) and bottoms out', () => {
    expect(restorePlan(position({ anchorSequence: null, scrollTop: 0 }), new Set())).toEqual({
      kind: 'bottom',
    })
  })
})

describe('softRevealScrollTop', () => {
  it('places the message in the lower portion of the viewport', () => {
    // elementTop = containerClientHeight compensates for the 0.4 offset.
    expect(softRevealScrollTop(400, 400)).toBe(240)
    expect(softRevealScrollTop(400, 300)).toBe(140)
  })

  it('clamps to zero (top) when the target sits high enough', () => {
    expect(softRevealScrollTop(400, 100)).toBe(0)
  })
})

describe('shouldStickOnDraftSend', () => {
  it('allows re-following only when autoscroll is enabled', () => {
    expect(shouldStickOnDraftSend(true)).toBe(true)
    expect(shouldStickOnDraftSend(false)).toBe(false)
  })
})