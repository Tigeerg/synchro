import i18n from '../i18n'

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status = 0, code = 'api_error') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

const STATUS_MESSAGE_KEYS: Record<number, string> = {
  400: 'errors.status.badRequest',
  401: 'errors.status.unauthorized',
  403: 'errors.status.forbidden',
  404: 'errors.status.notFound',
  409: 'errors.status.conflict',
  413: 'errors.status.tooLarge',
  422: 'errors.status.validation',
  429: 'errors.status.tooManyRequests',
  500: 'errors.status.internal',
  502: 'errors.status.badGateway',
  503: 'errors.status.unavailable',
  504: 'errors.status.gatewayTimeout',
}

const KNOWN_MESSAGE_KEYS: ReadonlyArray<readonly [string, string]> = [
  ['invalid credentials', 'errors.known.invalidCredentials'],
  ['incorrect email or password', 'errors.known.invalidCredentials'],
  ['invalid email or password', 'errors.known.invalidCredentials'],
  ['registration is closed', 'errors.known.registrationClosed'],
  ['registration closed', 'errors.known.registrationClosed'],
  ['owner account is already registered', 'errors.known.ownerRegistered'],
  ['account with this email already exists', 'errors.known.userExists'],
  ['account is disabled', 'errors.known.accountDisabled'],
  ['user already exists', 'errors.known.userExists'],
  ['email already registered', 'errors.known.userExists'],
  ['already registered', 'errors.known.userExists'],
  ['model is not available', 'errors.known.modelUnavailable'],
  ['model not available', 'errors.known.modelUnavailable'],
  ['provider configuration', 'errors.known.providerConfiguration'],
  ['synchro_secrets_key', 'errors.known.providerConfiguration'],
  ['cannot decrypt', 'errors.known.providerConfiguration'],
  ['message is empty', 'errors.known.messageEmpty'],
  ['title is empty', 'errors.known.titleEmpty'],
  ['tag name is empty', 'errors.known.tagNameEmpty'],
  ['not authenticated', 'errors.known.sessionExpired'],
  ['could not validate credentials', 'errors.known.sessionExpired'],
  ['token has expired', 'errors.known.sessionExpired'],
  ['invalid token', 'errors.known.sessionExpired'],
  ['invalid refresh token', 'errors.known.sessionExpired'],
  ['refresh token', 'errors.known.sessionExpired'],
  ['conversation not found', 'errors.known.conversationNotFound'],
  ['device not found', 'errors.known.deviceNotFound'],
  ['tag not found', 'errors.known.tagNotFound'],
  ['message not found', 'errors.known.messageNotFound'],
  ['not found', 'errors.known.recordNotFound'],
  ['already exists', 'errors.known.recordExists'],
  ['too many requests', 'errors.known.rateLimited'],
  ['rate limit', 'errors.known.rateLimited'],
  ['ai provider is unreachable', 'errors.known.modelTemporarilyUnavailable'],
  ['ai provider failed', 'errors.known.modelTemporarilyUnavailable'],
  ['upstream', 'errors.known.modelTemporarilyUnavailable'],
  ['timeout', 'errors.known.timeout'],
  ['permission', 'errors.known.forbidden'],
  ['forbidden', 'errors.known.forbidden'],
  ['internal', 'errors.known.internal'],
]

const PYDANTIC_HINT_KEYS: ReadonlyArray<readonly [string, string]> = [
  ['field required', 'errors.validation.fieldRequired'],
  ['value is not a valid email address', 'errors.validation.invalidEmail'],
  ['not a valid email', 'errors.validation.invalidEmail'],
  ['at least 10 characters', 'errors.validation.passwordTooShort'],
  ['at least 1 character', 'errors.validation.valueEmpty'],
  ['at most', 'errors.validation.tooLong'],
  ['should be a valid', 'errors.validation.invalidValue'],
  ['string should match pattern', 'errors.validation.invalidFormat'],
  ['input should be', 'errors.validation.invalidInput'],
]

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function hasCyrillic(value: string): boolean {
  return /[а-яё]/i.test(value)
}

function matchKnown(
  value: string,
  table: ReadonlyArray<readonly [string, string]>,
): string | null {
  const normalized = value.toLowerCase()
  for (const [needle, messageKey] of table) {
    if (normalized.includes(needle)) {
      return messageKey
    }
  }
  return null
}

export function localizeServerMessage(value: string | null | undefined, fallback: string): string {
  if (!value) {
    return fallback
  }
  const trimmed = value.trim()
  if (!trimmed) {
    return fallback
  }
  if (hasCyrillic(trimmed)) {
    return trimmed.length > 300 ? `${trimmed.slice(0, 297)}…` : trimmed
  }
  const key =
    matchKnown(trimmed, KNOWN_MESSAGE_KEYS) ?? matchKnown(trimmed, PYDANTIC_HINT_KEYS)
  return key ? i18n.t(key) : fallback
}

function extractDetail(payload: unknown): string | null {
  if (!isRecord(payload)) {
    return null
  }
  const detail = payload['detail']
  if (typeof detail === 'string') {
    return detail
  }
  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (isRecord(item)) {
        const message = item['msg']
        if (typeof message === 'string' && message.trim()) {
          return message
        }
      }
    }
  }
  return null
}

export function statusMessage(status: number): string {
  return i18n.t(STATUS_MESSAGE_KEYS[status] ?? 'errors.requestFailed')
}

export async function errorFromResponse(response: Response): Promise<ApiError> {
  const fallback = statusMessage(response.status)
  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    return new ApiError(fallback, response.status)
  }
  const detail = extractDetail(payload)
  if (detail) {
    const message = localizeServerMessage(detail, fallback)
    return new ApiError(message, response.status)
  }
  return new ApiError(fallback, response.status)
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  )
}

export function normalizeError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error
  }
  if (isAbortError(error)) {
    return new ApiError(i18n.t('errors.requestCancelled'), 0, 'aborted')
  }
  if (error instanceof TypeError) {
    return new ApiError(i18n.t('errors.network'), 0, 'network')
  }
  return new ApiError(i18n.t('errors.requestFailed'), 0, 'unknown')
}

export function toUserMessage(error: unknown): string {
  return normalizeError(error).message
}
