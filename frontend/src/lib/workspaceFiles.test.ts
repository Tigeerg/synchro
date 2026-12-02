import { describe, expect, it } from 'vitest'
import type { WorkspaceFile } from '../api/types'
import {
  childFolders,
  collectFolderPaths,
  filesInFolder,
  filesUnderFolder,
  filterWorkspaceFiles,
  folderBaseName,
  formatFileSize,
  groupWorkspaceFiles,
  isWithinFolder,
  normalizeFolder,
  parentFolder,
  resolveRelativeFile,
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

describe('folder path helpers', () => {
  it('derives the parent folder and the base name', () => {
    expect(parentFolder('a/b/c.txt')).toBe('a/b')
    expect(parentFolder('c.txt')).toBe('')
    expect(folderBaseName('a/b')).toBe('b')
    expect(folderBaseName('b')).toBe('b')
  })

  it('detects a folder being inside another one', () => {
    expect(isWithinFolder('a/b', 'a')).toBe(true)
    expect(isWithinFolder('a', 'a')).toBe(true)
    expect(isWithinFolder('ab', 'a')).toBe(false)
  })

  it('collects every ancestor folder and keeps reported empty folders', () => {
    const files = [file('1', 'a/b/c.txt'), file('2', 'root.txt')]
    expect(collectFolderPaths(files, ['empty'])).toEqual(['a', 'a/b', 'empty'])
  })

  it('lists files of one folder and direct child folders only', () => {
    const files = [file('1', 'a/x.txt'), file('2', 'a/b/y.txt'), file('3', 'root.txt')]
    const folders = collectFolderPaths(files)
    expect(filesInFolder(files, 'a').map((entry) => entry.name)).toEqual(['x.txt'])
    expect(filesInFolder(files, '').map((entry) => entry.name)).toEqual(['root.txt'])
    expect(childFolders(folders, '')).toEqual(['a'])
    expect(childFolders(folders, 'a')).toEqual(['a/b'])
  })

  it('searches by name and by path, case-insensitively', () => {
    const files = [file('1', 'docs/Report.PDF'), file('2', 'notes.txt')]
    expect(filterWorkspaceFiles(files, 'report')).toHaveLength(1)
    expect(filterWorkspaceFiles(files, 'docs')).toHaveLength(1)
    expect(filterWorkspaceFiles(files, '  ')).toHaveLength(2)
  })

  it('counts everything under a folder for the delete warning', () => {
    const files = [file('1', 'a/x.txt'), file('2', 'a/b/y.txt'), file('3', 'keep.txt')]
    expect(filesUnderFolder(files, 'a').map((entry) => entry.id)).toEqual(['1', '2'])
  })
})

describe('resolveRelativeFile (BUG-041)', () => {
  const files = [
    file('1', 'assets/diagram.svg'),
    file('2', 'docs/img/photo.png'),
    file('3', 'shared/logo.svg'),
  ]

  it('resolves ../ and ./ against the markdown location', () => {
    expect(resolveRelativeFile('docs/README.md', '../assets/diagram.svg', files)?.id).toBe('1')
    expect(resolveRelativeFile('docs/README.md', './img/photo.png', files)?.id).toBe('2')
    expect(resolveRelativeFile('docs/guide/deep.md', '../../shared/logo.svg', files)?.id).toBe('3')
  })

  it('treats a leading slash as the project root', () => {
    expect(resolveRelativeFile('docs/README.md', '/assets/diagram.svg', files)?.id).toBe('1')
  })

  it('decodes URL-encoded names', () => {
    const encoded = [file('4', 'docs/кар тинка.png')]
    expect(resolveRelativeFile('docs/README.md', './%D0%BA%D0%B0%D1%80%20%D1%82%D0%B8%D0%BD%D0%BA%D0%B0.png', encoded)?.id).toBe('4')
  })

  it('falls back to a unique file name when the folder does not match', () => {
    expect(resolveRelativeFile('docs/README.md', 'diagram.svg', files)?.id).toBe('1')
  })

  it('does not guess when several files share the name', () => {
    const duplicates = [file('1', 'a/logo.svg'), file('2', 'b/logo.svg')]
    expect(resolveRelativeFile('docs/README.md', 'logo.svg', duplicates)).toBeNull()
  })

  it('returns null when the path escapes the project or is missing', () => {
    expect(resolveRelativeFile('docs/README.md', '../../../etc/passwd', files)).toBeNull()
    expect(resolveRelativeFile('docs/README.md', './missing.png', files)).toBeNull()
  })
})