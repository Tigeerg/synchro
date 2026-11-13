// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest'
import type { AttachmentRead, WorkspaceFile } from '../api/types'
import {
  chatFilesPanelStorageKey,
  filterAttachments,
  filterWorkspaceFiles,
  matchesFileFilter,
  readChatFilesPanelOpen,
  writeChatFilesPanelOpen,
} from './chatFilesPanel'

function createStorage(): Storage {
  const store = new Map<string, string>()
  return {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => {
      store.set(key, value)
    },
    removeItem: (key) => {
      store.delete(key)
    },
    clear: () => store.clear(),
    key: () => null,
    get length() {
      return store.size
    },
  }
}

const localStorage = createStorage()

beforeEach(() => {
  localStorage.clear()
  Object.defineProperty(window, 'localStorage', { value: localStorage, configurable: true })
})

function file(id: string, name: string, path: string): WorkspaceFile {
  return {
    id,
    name,
    path,
    mime: 'text/plain',
    size_bytes: 10,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    extract_status: 'ready',
    extract_error: null,
    extracted_at: '2026-01-01T00:00:01Z',
  }
}

function attachment(id: string, name: string, path: string): AttachmentRead {
  return {
    id,
    file_id: `file-${id}`,
    name,
    path,
    mime: 'text/plain',
    size_bytes: 5,
    extract_status: 'ready',
    created_at: '2026-01-01T00:00:00Z',
  }
}

describe('chatFilesPanel storage', () => {
  it('scopes the key per chat', () => {
    expect(chatFilesPanelStorageKey('abc')).toBe('synchro.chatFilesPanel.open:abc')
  })

  it('defaults to closed when nothing is stored', () => {
    expect(readChatFilesPanelOpen('abc')).toBe(false)
  })

  it('reads the stored boolean', () => {
    localStorage.setItem(chatFilesPanelStorageKey('abc'), '1')
    expect(readChatFilesPanelOpen('abc')).toBe(true)
    localStorage.setItem(chatFilesPanelStorageKey('abc'), '0')
    expect(readChatFilesPanelOpen('abc')).toBe(false)
  })

  it('treats an unknown value as closed', () => {
    localStorage.setItem(chatFilesPanelStorageKey('abc'), 'not-a-boolean')
    expect(readChatFilesPanelOpen('abc')).toBe(false)
  })

  it('persists the open state', () => {
    writeChatFilesPanelOpen('abc', true)
    expect(localStorage.getItem(chatFilesPanelStorageKey('abc'))).toBe('1')
    writeChatFilesPanelOpen('abc', false)
    expect(localStorage.getItem(chatFilesPanelStorageKey('abc'))).toBe('0')
  })
})

describe('filter helpers', () => {
  it('matches an empty query as everything', () => {
    expect(matchesFileFilter('', 'a.txt', 'docs/a.txt')).toBe(true)
    expect(matchesFileFilter('   ', 'a.txt', 'docs/a.txt')).toBe(true)
  })

  it('matches by name case-insensitively', () => {
    expect(matchesFileFilter('PLAN', 'plan.md', 'docs/plan.md')).toBe(true)
    expect(matchesFileFilter('plan', 'PLAN.md', 'docs/plan.md')).toBe(true)
  })

  it('matches by path case-insensitively', () => {
    expect(matchesFileFilter('DOCS', 'plan.md', 'docs/plan.md')).toBe(true)
  })

  it('returns false when neither name nor path matches', () => {
    expect(matchesFileFilter('x', 'plan.md', 'docs/plan.md')).toBe(false)
  })

  it('filters workspace files by name or path', () => {
    const files = [file('1', 'plan.md', 'docs/plan.md'), file('2', 'readme.txt', 'root.txt')]
    expect(filterWorkspaceFiles(files, '')).toHaveLength(2)
    expect(filterWorkspaceFiles(files, 'plan').map((f) => f.id)).toEqual(['1'])
    expect(filterWorkspaceFiles(files, 'ROOT').map((f) => f.id)).toEqual(['2'])
    expect(filterWorkspaceFiles(files, 'docs').map((f) => f.id)).toEqual(['1'])
  })

  it('filters attachments by name or path', () => {
    const attachments = [
      attachment('1', 'report.pdf', 'reports/report.pdf'),
      attachment('2', 'notes.md', 'notes.md'),
    ]
    expect(filterAttachments(attachments, '')).toHaveLength(2)
    expect(filterAttachments(attachments, 'REPORT').map((a) => a.id)).toEqual(['1'])
    expect(filterAttachments(attachments, 'notes').map((a) => a.id)).toEqual(['2'])
  })
})