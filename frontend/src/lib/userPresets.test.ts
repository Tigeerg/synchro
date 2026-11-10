import { describe, expect, it } from 'vitest'
import type { UserPreset } from '../api/types'
import {
  findUserPreset,
  isUserPresetKey,
  isUserPresetDraftValid,
  resolvePresetName,
  roleOverridesToText,
  textToRoleOverrides,
  userPresetIdFromKey,
  userPresetKey,
} from './userPresets'

const preset = (overrides: Partial<UserPreset>): UserPreset => ({
  id: 'f3c7-0001',
  name: 'My preset',
  description: '',
  base_preset_key: null,
  override_instructions: '',
  replace_instructions: false,
  enabled: true,
  roles: [],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

describe('userPresetKey / isUserPresetKey / userPresetIdFromKey', () => {
  it('wraps and unwraps the user: prefix', () => {
    expect(userPresetKey('abc-123')).toBe('user:abc-123')
    expect(userPresetIdFromKey('user:abc-123')).toBe('abc-123')
    expect(userPresetIdFromKey('user:')).toBe(null)
    expect(userPresetIdFromKey('personal_assistant')).toBe(null)
    expect(userPresetIdFromKey(null)).toBe(null)
  })

  it('recognizes only non-empty user: keys', () => {
    expect(isUserPresetKey('user:abc')).toBe(true)
    expect(isUserPresetKey('user:')).toBe(false)
    expect(isUserPresetKey('personal_assistant')).toBe(false)
    expect(isUserPresetKey(null)).toBe(false)
    expect(isUserPresetKey(undefined)).toBe(false)
  })
})

describe('findUserPreset', () => {
  it('resolves a user key to the matching preset', () => {
    const list = [preset({ id: 'aaa', name: 'A' }), preset({ id: 'bbb', name: 'B' })]
    expect(findUserPreset(list, 'user:bbb')?.name).toBe('B')
    expect(findUserPreset(list, 'not-a-user-key')).toBeUndefined()
    expect(findUserPreset(list, 'user:missing')).toBeUndefined()
  })

  it('never matches built-in keys', () => {
    expect(findUserPreset([preset({})], 'personal_assistant')).toBeUndefined()
  })
})

describe('resolvePresetName', () => {
  it('prefers built-in presets and falls back to user presets', () => {
    const builtins = [{ key: 'personal_assistant', name: 'Assistant', description: '' }]
    const userPresets = [preset({ id: 'p1', name: 'Custom' })]
    expect(resolvePresetName(builtins, userPresets, 'personal_assistant')).toBe('Assistant')
    expect(resolvePresetName(builtins, userPresets, 'user:p1')).toBe('Custom')
    expect(resolvePresetName(builtins, userPresets, 'user:missing')).toBeNull()
    expect(resolvePresetName(builtins, userPresets, null)).toBeNull()
    expect(resolvePresetName(builtins, userPresets, '')).toBeNull()
  })
})

describe('isUserPresetDraftValid', () => {
  it('requires a name and stays within the override limit', () => {
    expect(isUserPresetDraftValid('', 'a')).toBe(false)
    expect(isUserPresetDraftValid('  ', 'a')).toBe(false)
    expect(isUserPresetDraftValid('Name', 'a')).toBe(true)
    expect(isUserPresetDraftValid('Name', 'x'.repeat(4000))).toBe(true)
    expect(isUserPresetDraftValid('Name', 'x'.repeat(4001))).toBe(false)
  })
})

describe('roleOverridesToText / textToRoleOverrides', () => {
  it('round-trips free text and decodes objects', () => {
    expect(roleOverridesToText('  hi ')).toBe('  hi ')
    expect(roleOverridesToText(null)).toBe('')
    expect(roleOverridesToText({ a: 1 })).toBe('{\n  "a": 1\n}')
    expect(roleOverridesToText(undefined)).toBe('')
  })

  it('trims and nulls empty override text', () => {
    expect(textToRoleOverrides('  ')).toBeNull()
    expect(textToRoleOverrides('  keep me  ')).toBe('keep me')
  })
})
