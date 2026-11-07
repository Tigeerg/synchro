import { describe, expect, it } from 'vitest'
import { oauthReasonKey, parseOAuthHash } from './oauthHash'

describe('parseOAuthHash', () => {
  it('parses a successful login with tokens', () => {
    const result = parseOAuthHash('#oauth=ok&access=aaa.bbb&refresh=ccc.ddd')
    expect(result).toEqual({
      status: 'ok',
      access: 'aaa.bbb',
      refresh: 'ccc.ddd',
    })
  })

  it('accepts a fragment without the leading hash', () => {
    expect(parseOAuthHash('oauth=ok&access=1&refresh=2').status).toBe('ok')
  })

  it('returns error instead of ok when tokens are missing', () => {
    const result = parseOAuthHash('#oauth=ok&access=only')
    expect(result).toEqual({ status: 'error', reason: 'missing_tokens' })
  })

  it('parses not_linked', () => {
    expect(parseOAuthHash('#oauth=not_linked')).toEqual({ status: 'not_linked' })
  })

  it('parses error with a reason', () => {
    expect(parseOAuthHash('#oauth=error&reason=denied')).toEqual({
      status: 'error',
      reason: 'denied',
    })
  })

  it('parses error without a reason', () => {
    expect(parseOAuthHash('#oauth=error')).toEqual({ status: 'error', reason: null })
  })

  it('returns none for an empty fragment', () => {
    expect(parseOAuthHash('')).toEqual({ status: 'none' })
  })

  it('returns none for an unrelated hash', () => {
    expect(parseOAuthHash('#message=hello')).toEqual({ status: 'none' })
  })

  it('keeps values with dots and dashes intact', () => {
    const result = parseOAuthHash('#oauth=ok&access=eyJ.h-k&refresh=eyJ.h-k')
    expect(result).toEqual({ status: 'ok', access: 'eyJ.h-k', refresh: 'eyJ.h-k' })
  })
})

describe('oauthReasonKey', () => {
  it('maps every backend reason code to its catalog key', () => {
    expect(oauthReasonKey('invalid_state')).toBe('auth.oauth.reasonInvalidState')
    expect(oauthReasonKey('provider_error')).toBe('auth.oauth.reasonProviderError')
    expect(oauthReasonKey('provider_not_configured')).toBe('auth.oauth.reasonNotConfigured')
    expect(oauthReasonKey('not_linked')).toBe('auth.oauth.reasonNotLinked')
    expect(oauthReasonKey('conflict')).toBe('auth.oauth.reasonConflict')
  })

  it('falls back to the unknown reason for empty or unrecognized values', () => {
    expect(oauthReasonKey(null)).toBe('auth.oauth.reasonUnknown')
    expect(oauthReasonKey(undefined)).toBe('auth.oauth.reasonUnknown')
    expect(oauthReasonKey('weird')).toBe('auth.oauth.reasonUnknown')
  })
})