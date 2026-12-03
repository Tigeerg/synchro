import type { ProviderKind, ProviderProfile } from '../api/types'

export const PROVIDER_KINDS: ProviderKind[] = [
  'openai_compatible',
  'gemini_direct',
  'anthropic_direct',
]

export type PricePair = [number, number]

export function providerKindKey(kind: ProviderKind): string {
  return `providers.kinds.${kind}`
}

/**
 * Currency of discovered prices before/after a discovery response.
 *
 * AITunnel publishes prices in RUB, OpenRouter in USD (the backend converts
 * them with `rub_per_usd`). Unknown/local providers have no automatic prices,
 * so the exchange-rate field is not needed there.
 */
export function inferPriceCurrency(
  kind: ProviderKind,
  baseUrl: string,
): 'RUB' | 'USD' | null {
  if (kind !== 'openai_compatible') {
    return null
  }
  let host = ''
  try {
    host = new URL(baseUrl).hostname.toLowerCase()
  } catch {
    host = (baseUrl.match(/^[a-z]+:\/\/([^/:]+)/i)?.[1] ?? '').toLowerCase()
  }
  if (host === 'api.aitunnel.ru' || host.endsWith('.aitunnel.ru')) {
    return 'RUB'
  }
  if (host === 'openrouter.ai' || host.endsWith('.openrouter.ai')) {
    return 'USD'
  }
  return null
}

/** Show the RUB/USD rate only when discovered prices are actually in USD. */
export function shouldShowRubRate(
  kind: ProviderKind,
  baseUrl: string,
  discovered: 'RUB' | 'USD' | null | undefined,
): boolean {
  return (discovered ?? inferPriceCurrency(kind, baseUrl)) === 'USD'
}

const MODEL_PROVIDER_LABELS: Record<string, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  google: 'Google',
  deepseek: 'DeepSeek',
  qwen: 'Qwen',
  meta: 'Meta',
  'meta-llama': 'Meta',
  mistral: 'Mistral',
  mistralai: 'Mistral',
  xai: 'xAI',
  'z-ai': 'Z.ai',
  zhipu: 'Z.ai',
  moonshot: 'Moonshot',
  moonshotai: 'Moonshot',
  cohere: 'Cohere',
  perplexity: 'Perplexity',
  ai21: 'AI21',
  amazon: 'Amazon',
  microsoft: 'Microsoft',
  nvidia: 'NVIDIA',
  allenai: 'AllenAI',
  baidu: 'Baidu',
  minimax: 'MiniMax',
  bytedance: 'ByteDance',
  upstage: 'Upstage',
  reka: 'Reka',
  liquid: 'Liquid AI',
  nousresearch: 'Nous Research',
  ibm: 'IBM',
  alibaba: 'Alibaba',
  preset: 'Preset',
}

/** Turn an API provider id such as `z-ai` into a readable label. */
export function formatModelProvider(provider: string | null | undefined): string {
  const key = (provider ?? '').trim().toLowerCase()
  if (!key) {
    return ''
  }
  const known = MODEL_PROVIDER_LABELS[key]
  if (known) {
    return known
  }
  return key
    .replace(/[-_]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

/** Split a textarea into an ordered, duplicate-free model list. */
export function parseModelsText(value: string): string[] {
  const seen = new Set<string>()
  const models: string[] = []
  for (const line of value.split(/\r?\n/)) {
    const model = line.trim()
    if (!model || seen.has(model)) {
      continue
    }
    seen.add(model)
    models.push(model)
  }
  return models
}

export function isPricePair(value: unknown): value is PricePair {
  return (
    Array.isArray(value) &&
    value.length === 2 &&
    value.every(
      (item) => typeof item === 'number' && Number.isFinite(item) && item >= 0,
    )
  )
}

export interface ParsedPrices {
  prices: Record<string, PricePair>
  invalid: boolean
}

/**
 * Parse the optional prices textarea. The accepted shape is
 * `{"model-id": [input, output]}` in roubles per 1M tokens.
 */
export function parsePricesText(value: string): ParsedPrices {
  const trimmed = value.trim()
  if (!trimmed) {
    return { prices: {}, invalid: false }
  }

  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    return { prices: {}, invalid: true }
  }

  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return { prices: {}, invalid: true }
  }

  const prices: Record<string, PricePair> = {}
  for (const [key, pair] of Object.entries(parsed)) {
    if (!key.trim() || !isPricePair(pair)) {
      return { prices: {}, invalid: true }
    }
    prices[key] = [pair[0], pair[1]]
  }
  return { prices, invalid: false }
}

export function serializePrices(prices: Record<string, PricePair>): string {
  if (Object.keys(prices).length === 0) {
    return ''
  }
  return JSON.stringify(prices, null, 2)
}

/**
 * The provider a chat actually runs on: its own snapshot first, then the
 * project's current provider, then the global server default (null). Disabled
 * or deleted profiles are skipped, matching the backend resolution order.
 */
export function effectiveChatProvider(
  profiles: ProviderProfile[],
  conversationProfileId: string | null | undefined,
  projectProvider: ProviderProfile | null | undefined,
): ProviderProfile | null {
  if (conversationProfileId) {
    const snapshot = profiles.find((profile) => profile.id === conversationProfileId)
    if (snapshot?.enabled) {
      return snapshot
    }
  }
  if (projectProvider?.enabled) {
    return projectProvider
  }
  return null
}

/**
 * Profiles available for selection in a project. Enabled profiles come first;
 * on edit the already selected profile stays visible even if it was disabled,
 * so saving an unrelated field does not silently reset it.
 */
export function selectableProviderProfiles(
  profiles: ProviderProfile[],
  currentId: string | null | undefined,
): ProviderProfile[] {
  const enabled = profiles.filter((profile) => profile.enabled)
  if (!currentId) {
    return enabled
  }
  const current = profiles.find((profile) => profile.id === currentId)
  if (current && !current.enabled) {
    return [...enabled, current]
  }
  return enabled
}
