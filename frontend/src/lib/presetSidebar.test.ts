import { describe, expect, it } from 'vitest'
import { presetSectionStorageKey } from './presetSidebar'

describe('presetSectionStorageKey', () => {
  it('scopes the storage key to the user id', () => {
    expect(presetSectionStorageKey('user-a')).toBe('synchro.presetSectionOpen:user-a')
    expect(presetSectionStorageKey('user-b')).toBe('synchro.presetSectionOpen:user-b')
    expect(presetSectionStorageKey('user-a')).not.toBe(presetSectionStorageKey('user-b'))
  })

  it('maps an anonymous user to null so nothing is read or saved', () => {
    expect(presetSectionStorageKey(null)).toBeNull()
  })
})