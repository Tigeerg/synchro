import { describe, expect, it } from 'vitest'
import {
  EXTRACT_POLL_DURATION_MS,
  EXTRACT_PREVIEW_MAX,
  extractPolicyKey,
  extractStatusKey,
  isExtractFinished,
  nextPollPlan,
  shouldPollExtract,
  truncateText,
} from './extract'

describe('extractStatusKey', () => {
  it('maps every status to an i18n catalog key', () => {
    expect(extractStatusKey('pending')).toBe('extract.status.pending')
    expect(extractStatusKey('ready')).toBe('extract.status.ready')
    expect(extractStatusKey('failed')).toBe('extract.status.failed')
    expect(extractStatusKey('unsupported')).toBe('extract.status.unsupported')
  })
})

describe('shouldPollExtract / isExtractFinished', () => {
  it('only polls while the status is pending', () => {
    expect(shouldPollExtract('pending')).toBe(true)
    expect(shouldPollExtract('ready')).toBe(false)
    expect(shouldPollExtract('failed')).toBe(false)
    expect(shouldPollExtract('unsupported')).toBe(false)
  })

  it('stops polling once a terminal status is reached', () => {
    expect(isExtractFinished('pending')).toBe(false)
    expect(isExtractFinished('ready')).toBe(true)
    expect(isExtractFinished('failed')).toBe(true)
    expect(isExtractFinished('unsupported')).toBe(true)
  })
})

describe('nextPollPlan', () => {
  it('is idle when nothing is pending', () => {
    expect(nextPollPlan(false, null, 1000)).toEqual({ deadline: null, shouldPoll: false })
    expect(nextPollPlan(false, 5000, 1000)).toEqual({ deadline: null, shouldPoll: false })
  })

  it('starts polling and opens a deadline when a pending file appears', () => {
    const now = 1000
    const plan = nextPollPlan(true, null, now)
    expect(plan.deadline).toBe(now + EXTRACT_POLL_DURATION_MS)
    expect(plan.shouldPoll).toBe(true)
  })

  it('continues polling and keeps the deadline unchanged while still pending', () => {
    const started = 1000
    const deadline = started + EXTRACT_POLL_DURATION_MS
    // Simulate repeated list refreshes inside the window: the deadline is stable.
    for (const now of [3000, 8000, 15000]) {
      expect(nextPollPlan(true, deadline, now)).toEqual({ deadline, shouldPoll: true })
    }
  })

  it('keeps the expired deadline and stops polling once the window passes', () => {
    const started = 1000
    const deadline = started + EXTRACT_POLL_DURATION_MS
    const expiredPlan = nextPollPlan(true, deadline, deadline + 1)
    expect(expiredPlan).toEqual({ deadline, shouldPoll: false })
    // A later re-evaluation must NOT reopen a fresh window: ceiling is monotonic.
    expect(nextPollPlan(true, expiredPlan.deadline, deadline + 5000)).toEqual({
      deadline,
      shouldPoll: false,
    })
  })
})

describe('truncateText', () => {
  it('keeps short text unchanged and trimmed', () => {
    expect(truncateText('  hello  ', 10)).toBe('hello')
    expect(truncateText('short')).toBe('short')
  })

  it('clamps over-long text and appends an ellipsis', () => {
    const longText = 'a'.repeat(EXTRACT_PREVIEW_MAX + 5)
    const result = truncateText(longText)
    expect(result.length).toBe(EXTRACT_PREVIEW_MAX + 1)
    expect(result.endsWith('…')).toBe(true)
    expect(result.startsWith('a'.repeat(EXTRACT_PREVIEW_MAX))).toBe(true)
  })

  it('clamps to an explicit limit', () => {
    expect(truncateText('abcdef', 3)).toBe('abc…')
  })

  it('handles empty input', () => {
    expect(truncateText('')).toBe('')
    expect(truncateText('   ')).toBe('')
  })
})

describe('extractPolicyKey', () => {
  it('maps every policy to a catalog key', () => {
    expect(extractPolicyKey('secrets')).toBe('extract.policy_secrets')
    expect(extractPolicyKey('pii')).toBe('extract.policy_pii')
    expect(extractPolicyKey('strict')).toBe('extract.policy_strict')
  })
})