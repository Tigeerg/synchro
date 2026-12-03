import { describe, expect, it } from 'vitest'
import type { ProviderProfile } from '../api/types'
import {
  effectiveChatProvider,
  formatModelProvider,
  inferPriceCurrency,
  parseModelsText,
  parsePricesText,
  selectableProviderProfiles,
  serializePrices,
  shouldShowRubRate,
} from './providers'

function profile(id: string, enabled: boolean): ProviderProfile {
  return {
    id,
    name: id,
    kind: 'openai_compatible',
    base_url: null,
    has_key: false,
    api_key_hint: null,
    models: ['mock'],
    image_models: [],
    video_models: [],
    speech_models: [],
    model_providers: {},
    default_model: 'mock',
    default_image_model: null,
    default_video_model: null,
    default_audio_model: null,
    prices: {},
    enabled,
    created_at: '',
    updated_at: '',
  }
}

describe('effectiveChatProvider', () => {
  it('prefers the enabled conversation snapshot over the project provider', () => {
    const snapshot = profile('chat-profile', true)
    const project = profile('project-profile', true)
    expect(effectiveChatProvider([snapshot, project], snapshot.id, project)?.id).toBe(
      'chat-profile',
    )
  })

  it('falls back to the project when the snapshot is disabled or missing', () => {
    const snapshot = profile('chat-profile', false)
    const project = profile('project-profile', true)
    expect(effectiveChatProvider([snapshot, project], snapshot.id, project)?.id).toBe(
      'project-profile',
    )
    expect(effectiveChatProvider([project], 'deleted-id', project)?.id).toBe('project-profile')
  })

  it('returns null when both are disabled, meaning the global provider', () => {
    const project = profile('project-profile', false)
    expect(effectiveChatProvider([project], null, project)).toBeNull()
  })
})

describe('price currency for the exchange-rate field', () => {
  it('recognises AITunnel as RUB and OpenRouter as USD', () => {
    expect(inferPriceCurrency('openai_compatible', 'https://api.aitunnel.ru/v1')).toBe('RUB')
    expect(inferPriceCurrency('openai_compatible', 'https://openrouter.ai/api/v1')).toBe('USD')
  })

  it('has no currency for direct or unknown providers', () => {
    expect(inferPriceCurrency('gemini_direct', '')).toBeNull()
    expect(inferPriceCurrency('openai_compatible', 'http://localhost:11434/v1')).toBeNull()
  })

  it('shows the rate only for USD prices, including a discovery override', () => {
    expect(shouldShowRubRate('openai_compatible', 'https://openrouter.ai/api/v1', null)).toBe(true)
    expect(shouldShowRubRate('openai_compatible', 'https://api.aitunnel.ru/v1', null)).toBe(false)
    expect(shouldShowRubRate('openai_compatible', 'https://custom.example/v1', 'USD')).toBe(true)
    expect(shouldShowRubRate('openai_compatible', 'https://custom.example/v1', 'RUB')).toBe(false)
  })
})

describe('parseModelsText', () => {
  it('trims lines, drops blanks and removes duplicates', () => {
    expect(parseModelsText('model-a\n\n model-b \r\nmodel-a\n')).toEqual(['model-a', 'model-b'])
  })

  it('returns an empty list for blank input', () => {
    expect(parseModelsText('   \n  ')).toEqual([])
  })
})

describe('parsePricesText', () => {
  it('parses a valid price map', () => {
    expect(parsePricesText('{"model-a": [10, 30]}')).toEqual({
      prices: { 'model-a': [10, 30] },
      invalid: false,
    })
  })

  it('treats an empty value as an empty map', () => {
    expect(parsePricesText('  ')).toEqual({ prices: {}, invalid: false })
  })

  it('rejects malformed JSON and invalid pairs', () => {
    expect(parsePricesText('{not json').invalid).toBe(true)
    expect(parsePricesText('[]').invalid).toBe(true)
    expect(parsePricesText('{"model-a": [10]}').invalid).toBe(true)
    expect(parsePricesText('{"model-a": [-1, 2]}').invalid).toBe(true)
    expect(parsePricesText('{"model-a": "10"}').invalid).toBe(true)
  })

  it('round-trips through serializePrices', () => {
    const prices = { 'model-a': [10, 30] as [number, number] }
    expect(parsePricesText(serializePrices(prices))).toEqual({ prices, invalid: false })
  })
})

describe('selectableProviderProfiles', () => {
  it('returns only enabled profiles when nothing is selected', () => {
    const profiles = [profile('a', true), profile('b', false)]
    expect(selectableProviderProfiles(profiles, null).map((item) => item.id)).toEqual(['a'])
  })

  it('keeps a disabled profile that is currently selected', () => {
    const profiles = [profile('a', true), profile('b', false)]
    expect(selectableProviderProfiles(profiles, 'b').map((item) => item.id)).toEqual(['a', 'b'])
  })

  it('does not duplicate an enabled current profile', () => {
    const profiles = [profile('a', true), profile('b', true)]
    expect(selectableProviderProfiles(profiles, 'b').map((item) => item.id)).toEqual(['a', 'b'])
  })
})

describe('formatModelProvider', () => {
  it('formats known provider ids', () => {
    expect(formatModelProvider('openai')).toBe('OpenAI')
    expect(formatModelProvider('z-ai')).toBe('Z.ai')
    expect(formatModelProvider('xai')).toBe('xAI')
    expect(formatModelProvider('moonshotai')).toBe('Moonshot')
  })

  it('falls back to readable words and handles empty values', () => {
    expect(formatModelProvider('some-provider_name')).toBe('Some Provider Name')
    expect(formatModelProvider(null)).toBe('')
    expect(formatModelProvider('  ')).toBe('')
  })
})
