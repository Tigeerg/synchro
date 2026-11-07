import { describe, expect, it } from 'vitest'
import type { WorkspaceFile } from '../api/types'
import {
  formatFileSize,
  groupWorkspaceFiles,
  normalizeFolder,
  validateUploadInput,
} from './workspaceFiles'

function file(id: string, path: string, size = 10): WorkspaceFile {
  return {
    id,
    path,
    name: path.split('/').pop() ?? path,
    mime: 'text/plain',
    size_bytes: size,
    created_at: '2026-11-07T10:00:00Z',
    updated_at: '2026-11-07T10:00:00Z',
    extract_status: 'pending',
    extract_error: null,
    extracted_at: null,
  }
}

describe('formatFileSize', () => {
  it('formats bytes into human readable units', () => {
    expect(formatFileSize(0)).toBe('0 B')
    expect(formatFileSize(512)).toBe('512 B')
    expect(formatFileSize(1536)).toBe('1.5 KB')
    expect(formatFileSize(1048576)).toBe('1 MB')
    expect(formatFileSize(25 * 1024 * 1024)).toBe('25 MB')
  })

  it('guards against invalid values', () => {
    expect(formatFileSize(-5)).toBe('0 B')
    expect(formatFileSize(Number.NaN)).toBe('0 B')
  })
})

describe('normalizeFolder', () => {
  it('cleans surrounding slashes, whitespace and backslashes', () => {
    expect(normalizeFolder('docs')).toBe('docs')
    expect(normalizeFolder(' docs/ ')).toBe('docs')
    expect(normalizeFolder('/docs/')).toBe('docs')
    expect(normalizeFolder('\\docs\\sub')).toBe('docs/sub')
    expect(normalizeFolder('a//b')).toBe('a/b')
  })

  it('returns empty for invalid or empty values', () => {
    expect(normalizeFolder('')).toBe('')
    expect(normalizeFolder('   ')).toBe('')
    expect(normalizeFolder('.')).toBe('')
    expect(normalizeFolder('..')).toBe('')
    expect(normalizeFolder('a/../b')).toBe('')
  })
})

describe('validateUploadInput', () => {
  it('rejects a missing or empty file', () => {
    expect(validateUploadInput(null, 'docs')).toBe('no-file')
    expect(validateUploadInput({ size: 0 }, 'docs')).toBe('empty-file')
    expect(validateUploadInput({ size: 100 }, 'docs')).toBe('ready')
  })

  it('rejects an invalid folder', () => {
    expect(validateUploadInput({ size: 100 }, '..')).toBe('invalid-folder')
    expect(validateUploadInput({ size: 100 }, '')).toBe('ready')
  })
})

describe('groupWorkspaceFiles', () => {
  it('groups files by their first path segment', () => {
    const tree = groupWorkspaceFiles([
      file('a', 'docs/report.pdf'),
      file('b', 'report.pdf'),
      file('c', 'docs/plan.md'),
      file('d', 'rules/prd.md'),
    ])
    expect(tree.root.map((f) => f.name)).toEqual(['report.pdf'])
    expect(tree.folders.map((folder) => folder.name)).toEqual(['docs', 'rules'])
    expect(tree.folders[0]?.files.map((f) => f.name)).toEqual(['report.pdf', 'plan.md'])
  })

  it('returns only root files when nothing is nested', () => {
    const tree = groupWorkspaceFiles([file('a', 'a.txt'), file('b', 'b.txt')])
    expect(tree.root).toHaveLength(2)
    expect(tree.folders).toEqual([])
  })
})