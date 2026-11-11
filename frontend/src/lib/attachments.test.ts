import { describe, expect, it } from 'vitest'
import type { AttachmentRead, WorkspaceFile } from '../api/types'
import {
  attachmentsByMessage,
  buildAttachRequest,
  filterWorkspaceFiles,
  freeAttachments,
  isAttached,
} from './attachments'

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

function attachment(id: string, messageId: string | null): AttachmentRead {
  return {
    id,
    file_id: `file-${id}`,
    name: `${id}.txt`,
    path: `${id}.txt`,
    mime: 'text/plain',
    size_bytes: 123,
    extract_status: 'ready',
    message_id: messageId,
    created_at: '',
  }
}

describe('attachmentsByMessage', () => {
  it('groups attachments by their message id', () => {
    const attachments = [
      attachment('a', 'm1'),
      attachment('b', 'm2'),
      attachment('c', 'm1'),
    ]
    expect(attachmentsByMessage(attachments)).toEqual({
      m1: [attachment('a', 'm1'), attachment('c', 'm1')],
      m2: [attachment('b', 'm2')],
    })
  })

  it('excludes free attachments that have no message id', () => {
    const attachments = [
      attachment('a', 'm1'),
      attachment('b', null),
      attachment('c', undefined as unknown as string | null),
    ]
    expect(Object.keys(attachmentsByMessage(attachments))).toEqual(['m1'])
  })

  it('returns an empty map for no attachments', () => {
    expect(attachmentsByMessage([])).toEqual({})
  })
})

describe('freeAttachments', () => {
  it('keeps only attachments still free in the composer', () => {
    const attachments = [
      attachment('a', null),
      attachment('b', undefined as unknown as string | null),
      attachment('c', 'm1'),
    ]
    expect(freeAttachments(attachments).map((item) => item.id)).toEqual(['a', 'b'])
  })
})
