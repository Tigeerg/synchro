import { describe, expect, it } from 'vitest'
import type { Model, ProviderProfile } from '../api/types'
import {
  compactAgentModels,
  pruneAgentModelsByAvailable,
  pruneAgentModelsByRoles,
  roleModelOptions,
} from './projectModels'

const profiles: ProviderProfile[] = [
  {
    id: 'p1',
    name: 'AITunnel',
    kind: 'openai_compatible',
    base_url: null,
    has_key: true,
    api_key_hint: null,
    models: ['deepseek-v3', 'deepseek-r1'],
    image_models: [],
    video_models: [],
    speech_models: [],
    model_providers: {},
    default_model: 'deepseek-v3',
    default_image_model: null,
    default_video_model: null,
    default_audio_model: null,
    prices: {},
    enabled: true,
    created_at: '',
    updated_at: '',
  },
]

const globalModels: Model[] = [
  { id: 'gpt-4o', name: 'GPT-4o', provider: 'openai' },
  { id: 'gemini-2.0', name: 'Gemini 2.0', provider: 'google' },
]

describe('roleModelOptions', () => {
  it('uses the selected provider profile models', () => {
    expect(roleModelOptions('p1', profiles, globalModels)).toEqual([
      'deepseek-v3',
      'deepseek-r1',
    ])
  })

  it('falls back to global models when no provider is selected', () => {
    expect(roleModelOptions('', profiles, globalModels)).toEqual(['gpt-4o', 'gemini-2.0'])
  })

  it('returns an empty list for an unknown provider', () => {
    expect(roleModelOptions('missing', profiles, globalModels)).toEqual([])
  })
})

describe('pruneAgentModelsByRoles', () => {
  it('removes the entry of an unselected role', () => {
    expect(
      pruneAgentModelsByRoles(
        { curator: 'deepseek-v3', secretary: 'deepseek-r1' },
        ['curator'],
      ),
    ).toEqual({ curator: 'deepseek-v3' })
  })
})

describe('pruneAgentModelsByAvailable', () => {
  it('resets a model that changed provider and is no longer offered', () => {
    expect(
      pruneAgentModelsByAvailable({ curator: 'gpt-4o', secretary: 'deepseek-v3' }, [
        'deepseek-v3',
        'deepseek-r1',
      ]),
    ).toEqual({ curator: '', secretary: 'deepseek-v3' })
  })

  it('drops a saved role model that is missing from the provider on init', () => {
    // Edit flow: a saved override whose model left the provider's list must be
    // reset to "as the project" so the submit payload stays valid (no 422).
    const available = roleModelOptions('p1', profiles, globalModels)
    const cleaned = pruneAgentModelsByAvailable({ curator: 'gpt-4o' }, available)
    expect(cleaned).toEqual({ curator: '' })
    expect(compactAgentModels(cleaned)).toEqual({})
  })
})

describe('compactAgentModels', () => {
  it('keeps only filled model entries', () => {
    expect(compactAgentModels({ curator: 'deepseek-v3', secretary: '', notes: '  ' })).toEqual({
      curator: 'deepseek-v3',
    })
  })

  it('trims values', () => {
    expect(compactAgentModels({ curator: ' deepseek-r1 ' })).toEqual({
      curator: 'deepseek-r1',
    })
  })

  it('returns an empty object when nothing is set', () => {
    expect(compactAgentModels({ curator: '' })).toEqual({})
  })

  it('has an empty payload when all models are cleared', () => {
    // Cleaning every override ("like the project" everywhere) still sends a
    // non-null `{}` so the server drops the previously saved values.
    expect(compactAgentModels({ curator: '', secretary: '  ' })).toEqual({})
  })
})