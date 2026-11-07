export type OAuthHashResult =
  | { status: 'ok'; access: string; refresh: string }
  | { status: 'not_linked' }
  | { status: 'error'; reason: string | null }
  | { status: 'none' }

/**
 * Parse the URL fragment the OAuth callback redirects to, e.g.
 * `#oauth=ok&access=<jwt>&refresh=<jwt>`. Accepts fragments with or without
 * the leading `#`. Anything that is not one of the known `oauth` values is
 * treated as "no OAuth result".
 */
export function parseOAuthHash(hash: string): OAuthHashResult {
  const raw = hash.startsWith('#') ? hash.slice(1) : hash
  if (!raw) {
    return { status: 'none' }
  }
  const params = new URLSearchParams(raw)
  const oauth = params.get('oauth')
  if (oauth === 'ok') {
    const access = params.get('access')
    const refresh = params.get('refresh')
    if (access && refresh) {
      return { status: 'ok', access, refresh }
    }
    return { status: 'error', reason: 'missing_tokens' }
  }
  if (oauth === 'not_linked') {
    return { status: 'not_linked' }
  }
  if (oauth === 'error') {
    return { status: 'error', reason: params.get('reason') }
  }
  return { status: 'none' }
}

const REASON_KEYS: Record<string, string> = {
  invalid_state: 'auth.oauth.reasonInvalidState',
  provider_error: 'auth.oauth.reasonProviderError',
  provider_not_configured: 'auth.oauth.reasonNotConfigured',
  not_linked: 'auth.oauth.reasonNotLinked',
  conflict: 'auth.oauth.reasonConflict',
}

/** Map a stable backend reason code to a translation key, with a fallback. */
export function oauthReasonKey(reason: string | null | undefined): string {
  return (reason && REASON_KEYS[reason]) || 'auth.oauth.reasonUnknown'
}