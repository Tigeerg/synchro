import { describe, expect, it } from 'vitest'
import type { WorkspaceFile } from '../api/types'
import { buildAttachRequest, filterWorkspaceFiles, isAttached } from './attachments'

function file(id: string, name: string, path: string): WorkspaceFile {
  return {
    id,
    path,
    name,
    mime: 'text/plain',
    size_bytes: 10,
    created_at: '',
    updated_at: '',
    extract_status: 'ready',
    extract_error: null,
    extracted_at: null,
  }
}

describe('buildAttachRequest', () => {
  it('builds the POST body with the file id', () => {
    expect(buildAttachRequest('file-1')).toEqual({ file_id: 'file-1' })
  })
})

describe('isAttached', () => {
  it('returns true when the file is already added', () => {
    const files = [file('a', 'a.txt', 'a.txt'), file('b', 'b.txt', 'docs/b.txt')]
    expect(isAttached(files, 'b')).toBe(true)
    expect(isAttached(files, 'missing')).toBe(false)
  })
})

describe('filterWorkspaceFiles', () => {
  const files = [
    file('1', 'report.pdf', 'docs/report.pdf'),
    file('2', 'notes.txt', 'notes.txt'),
    file('3', 'Data.csv', 'exports/Data.csv'),
  ]

  it('returns everything for an empty query', () => {
    expect(filterWorkspaceFiles(files, '')).toEqual(files)
    expect(filterWorkspaceFiles(files, '   ')).toEqual(files)
  })

  it('matches by name case-insensitively', () => {
    const result = filterWorkspaceFiles(files, 'report')
    expect(result.map((f) => f.id)).toEqual(['1'])
  })

  it('matches by path', () => {
    const result = filterWorkspaceFiles(files, 'exports')
    expect(result.map((f) => f.id)).toEqual(['3'])
  })

  it('returns an empty list when nothing matches', () => {
    expect(filterWorkspaceFiles(files, 'zzz')).toEqual([])
  })
})
