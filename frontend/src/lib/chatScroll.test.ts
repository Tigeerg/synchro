import { describe, expect, it } from 'vitest'
import {
  anchorScrollTop,
  chatScrollStorageKey,
  restorePlan,
  shouldStickOnDraftSend,
  softRevealScrollTop,
  type ChatScrollPosition,
} from './chatScroll'

function position(overrides: Partial<ChatScrollPosition> = {}): ChatScrollPosition {
  return { anchorSequence: null, anchorOffset: null, scrollTop: 0, savedAt: 0, ...overrides }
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

  it('prefers the anchor when its sequence is loaded, keeping the saved offset', () => {
    const saved = position({ anchorSequence: 7, anchorOffset: -120, scrollTop: 500 })
    expect(restorePlan(saved, new Set([7, 8, 9]))).toEqual({
      kind: 'anchor',
      sequence: 7,
      offset: -120,
    })
  })

  it('keeps a null offset when the saved position predates offsets', () => {
    const saved = position({ anchorSequence: 7, scrollTop: 500 })
    expect(restorePlan(saved, new Set([7, 8, 9]))).toEqual({
      kind: 'anchor',
      sequence: 7,
      offset: null,
    })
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

describe('anchorScrollTop', () => {
  it('restores the exact position from the anchor offset', () => {
    // Anchor top was 120px above the viewport edge (offset -120); its current
    // top is -1000 relative to the container at scrollTop 12000.
    // New scrollTop = currentTop + scrollTop - offset = -1000 + 12000 + 120 = 11120.
    expect(anchorScrollTop(-1000, 12000, -120)).toBe(11120)
  })

  it('keeps the position when the anchor sits at the top edge', () => {
    expect(anchorScrollTop(0, 5000, 0)).toBe(5000)
  })

  it('clamps to zero near the start of the list', () => {
    // target = -10 + 5 - 100 = -105 -> clamped to 0.
    expect(anchorScrollTop(-10, 5, 100)).toBe(0)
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